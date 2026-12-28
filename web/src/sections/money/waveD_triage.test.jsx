import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import { installShortcuts } from '../../shared/shortcuts.js';
import { resetFolds } from '../../shared/folds.js';
import { setViewer } from '../../shared/viewer.js';
import partnerMoneyActivity from '../../test/fixtures/partner-money-activity.json';
import Activity from './Activity.jsx';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() } };
});

const CATS = [
  { id: 'eating_out', name: 'Eating out', kind: 'spend', parent: null },
  { id: 'coffee', name: 'Coffee', kind: 'spend', parent: 'eating_out' },
  { id: 'groceries', name: 'Groceries', kind: 'spend', parent: null },
  { id: 'bills', name: 'Bills', kind: 'bills', parent: null },
];

const TX = (over = {}) => ({
  id: 't1',
  date: '2026-11-20',
  amount: 14.5,
  name: 'BLUE BOTTLE',
  merchant_name: 'Blue Bottle',
  merchant_key: 'm:blue-bottle',
  kind: 'spend',
  category: 'eating_out',
  category_name: 'Eating out',
  category_source: 'claude',
  guess: 1,
  account_name: 'Sapphire',
  account_mask: '1004',
  private: false,
  category_hidden: false,
  pending: 0,
  note: '',
  shared: 0,
  looked_at: null,
  ...over,
});

function setMedium(on) {
  window.matchMedia = vi.fn((query) => ({
    matches: on && (query.includes('600') || query.includes('840')),
    media: query,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }));
}

beforeEach(() => {
  vi.clearAllMocks();
  resetFolds();
  setViewer(null);
  setMedium(true);
});

afterEach(() => {
  cleanup();
  setViewer(null);
  delete window.matchMedia;
});

function setupActivity(items, { needYou = [], summary = { count: items.length, spent: 20, income: 0, net: -20, unreviewed: 1 } } = {}) {
  money.get.mockImplementation((path) => {
    if (path === '/activity') return Promise.resolve({ items, next: null, sort: 'newest', summary });
    if (path === '/review') return Promise.resolve({ need_you: needYou, need_count: needYou.length, sorted: [], sorted_count: 0, auto: null });
    if (path === '/overview') return Promise.resolve({ accounts: [] });
    if (path === '/categories') return Promise.resolve({ items: CATS });
    if (path === '/tags') return Promise.resolve({ items: [] });
    return Promise.resolve({});
  });
}

describe('C on a row (usability review, Dec 27 2026)', () => {
  const pressC = async (tx) => {
    setupActivity([tx]);
    window.matchMedia = (query) => ({ matches: /hover: hover|pointer: fine/.test(query), media: query, addEventListener() {}, removeEventListener() {} });
    const stop = installShortcuts();
    render(<MemoryRouter><Activity /></MemoryRouter>);
    const row = await waitFor(() => { const el = document.querySelector('button.money-tx'); expect(el).toBeTruthy(); return el; });
    row.focus();
    fireEvent.keyDown(row, { key: 'c' });
    return stop;
  };

  it('opens the category box: letters look for one, and only Enter saves', async () => {
    const tx = TX();
    money.patch.mockResolvedValue({ transaction: { ...tx, category: 'groceries', category_name: 'Groceries' } });
    const stop = await pressC(tx);
    const search = await screen.findByRole('combobox', { name: 'Filter categories' });
    fireEvent.change(search, { target: { value: 'g' } });
    fireEvent.change(search, { target: { value: 'groc' } });
    expect(money.patch).not.toHaveBeenCalled();
    fireEvent.keyDown(search, { key: 'Enter' });
    await waitFor(() => expect(money.patch).toHaveBeenCalledWith('/transactions/t1', { category: 'groceries' }));
    expect(money.patch).toHaveBeenCalledTimes(1);
    await waitFor(() => expect(document.activeElement?.dataset.tx).toBe('t1'));
    stop();
  });

  it('a split purchase opens its sheet instead', async () => {
    const stop = await pressC(TX({ split: true }));
    await screen.findByRole('dialog');
    expect(screen.queryByRole('combobox', { name: 'Filter categories' })).toBeNull();
    stop();
  });
});

describe('Wave D1: inline triage', () => {
  it('1-tap checkmark marks an unreviewed purchase looked over and has no nested buttons', async () => {
    const tx = TX();
    setupActivity([tx]);
    money.patch.mockResolvedValue({ transaction: { ...tx, looked_at: '2026-11-25T10:00:00Z' } });

    const { container } = render(<MemoryRouter><Activity /></MemoryRouter>);
    const lookBtn = await screen.findByRole('button', { name: 'Mark Blue Bottle looked over' });

    // Never nest interactive elements inside .money-tx or any other button/link.
    expect(container.querySelector('button button, a button, button a')).toBeNull();
    expect(lookBtn.closest('button.money-tx')).toBeNull();
    expect(lookBtn.closest('.money-tx-wrap')?.querySelector('button.money-tx')).toBeTruthy();

    fireEvent.click(lookBtn);
    await waitFor(() => expect(money.patch).toHaveBeenCalledWith('/transactions/t1', { looked: true }));
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Mark Blue Bottle looked over' })).toBeNull());
  });

  it('D-N6/D4/G6: 1-click category pill opens grouped listbox popover, gates Always for [Shop] on offer_rule with RulePreview, and stacks Undo (N)', async () => {
    const tx = TX({ category: null, category_name: null, guess: 0 });
    const updated = { ...tx, category: 'coffee', category_name: 'Coffee', looked_at: '2026-11-25T10:00:00Z' };
    setupActivity([tx]);
    money.patch.mockResolvedValue({
      transaction: updated,
      undo: 41,
      offer_rule: { would_change: 2 },
    });
    money.post.mockImplementation((path) => {
      if (path === '/rules/preview') {
        return Promise.resolve({
          items: [
            { id: 't-old-1', date: '2026-11-10', name: 'BLUE BOTTLE', amount: 6.5, category_name: 'Not sorted', account_name: 'Sapphire' },
            { id: 't-old-2', date: '2026-11-05', name: 'BLUE BOTTLE', amount: 7.0, category_name: 'Not sorted', account_name: 'Sapphire' },
          ],
          would_change: 2,
          left_in_groceries: 0,
        });
      }
      if (path === '/rules') return Promise.resolve({ ok: true, id: 7, changed: 2, undo: 88 });
      if (path === '/transactions/batch/undo') return Promise.resolve({ restored: 1 });
      return Promise.resolve({});
    });

    render(<MemoryRouter><Activity /></MemoryRouter>);
    const pill = await screen.findByRole('button', { name: 'Categorize' });
    fireEvent.click(pill);

    const dialog = await screen.findByRole('dialog', { name: 'Category' });
    const search = within(dialog).getByRole('combobox', { name: 'Filter categories' });
    expect(within(dialog).getByRole('listbox', { name: 'Categories' })).toBeInTheDocument();
    expect(within(dialog).getByRole('option', { name: 'Eating out (any)' })).toBeTruthy();
    expect(within(dialog).getByRole('option', { name: 'Groceries' })).toBeTruthy();

    // Keyboard ArrowDown / Enter picks the highlighted option inside the listbox
    fireEvent.change(search, { target: { value: 'Coffee' } });
    expect(within(dialog).queryByRole('option', { name: 'Groceries' })).toBeNull();
    expect(within(dialog).getByRole('option', { name: 'Eating out › Coffee' })).toBeTruthy();
    fireEvent.keyDown(search, { key: 'Enter' });

    await waitFor(() => expect(money.patch).toHaveBeenCalledWith('/transactions/t1', { category: 'coffee' }));
    await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Category' })).toBeNull());

    const status = await screen.findByRole('status');
    expect(status.textContent).toContain('Moved to Eating out › Coffee');
    const ruleBtn = within(status).getByRole('button', { name: 'Always for Blue Bottle' });
    expect(within(status).getByRole('button', { name: 'Undo: Eating out › Coffee → Blue Bottle' })).toBeTruthy();

    // D4: clicking Always triggers RulePreview so earlier purchases can be unticked
    fireEvent.click(ruleBtn);
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/rules/preview', { transaction_id: 't1', category: 'coffee' }));
    const checkboxes = await screen.findAllByRole('checkbox');
    expect(checkboxes).toHaveLength(2);
    fireEvent.click(checkboxes[1]); // untick t-old-2
    fireEvent.click(screen.getByRole('button', { name: 'Save and move 1' }));

    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/rules', {
      transaction_id: 't1',
      category: 'coffee',
      only: ['t-old-1', 't1'],
    }));
    expect(await screen.findByText('Rule saved, and 1 earlier purchase moved')).toBeTruthy();

    // H1/G6: both rule undo (88) and category undo (41) remain in stack and name the next reversal
    const undo2 = screen.getByRole('button', { name: /Undo: Rule: .*Blue Bottle \(2\)/ });
    const loadsBeforeUndo = money.get.mock.calls.filter(([p]) => p === '/activity').length;
    fireEvent.click(undo2);
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/transactions/batch/undo', { undo: 88 }));
    expect(await screen.findByText('Undone')).toBeTruthy();
    // Calls load() once per Undo (not twice)
    expect(money.get.mock.calls.filter(([p]) => p === '/activity').length).toBe(loadsBeforeUndo + 1);

    // Pop the second undo (41)
    fireEvent.click(screen.getByRole('button', { name: 'Undo: Eating out › Coffee → Blue Bottle' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/transactions/batch/undo', { undo: 41 }));
  });

  it('D4: hides Always for [Shop] when PATCH response omits offer_rule', async () => {
    const tx = TX({ category: null, category_name: null, guess: 0 });
    const updated = { ...tx, category: 'groceries', category_name: 'Groceries', looked_at: '2026-11-25T10:00:00Z' };
    setupActivity([tx]);
    money.patch.mockResolvedValue({ transaction: updated, undo: 42, offer_rule: null });

    render(<MemoryRouter><Activity /></MemoryRouter>);
    fireEvent.click(await screen.findByRole('button', { name: 'Categorize' }));
    const dialog = await screen.findByRole('dialog', { name: 'Category' });
    fireEvent.click(within(dialog).getByRole('option', { name: 'Groceries' }));

    const status = await screen.findByRole('status');
    expect(status.textContent).toContain('Moved to Groceries');
    expect(within(status).queryByRole('button', { name: /Always for/ })).toBeNull();
  });

  it('renders a static locked Private pill when category_hidden or private for partner and never opens picker', async () => {
    setViewer({ role: 'partner', name: 'Sam', ownerName: 'Robin' });
    const hiddenTx = TX({
      id: 't-hidden',
      name: 'Surprise',
      merchant_name: null,
      merchant_key: null,
      private: true,
      category: null,
      category_name: null,
      category_hidden: true,
      looked_at: '2026-11-21T00:00:00Z',
    });
    setupActivity([hiddenTx], { summary: { count: 1, spent: 14.5, income: 0, net: -14.5, unreviewed: 0 } });

    const { container } = render(<MemoryRouter><Activity /></MemoryRouter>);
    const rowBtn = await screen.findByRole('button', { name: /Surprise/ });
    const rowItem = rowBtn.closest('.money-tx-item');

    const lockedPill = container.querySelector('.money-cat-pill.is-locked');
    expect(lockedPill).toBeTruthy();
    expect(lockedPill.tagName).toBe('SPAN');
    expect(lockedPill.textContent).toBe('Private');
    expect(within(rowItem).queryByRole('button', { name: 'Private' })).toBeNull();
    expect(within(rowItem).queryByRole('button', { name: 'Categorize' })).toBeNull();

    fireEvent.click(lockedPill);
    expect(screen.queryByRole('dialog', { name: 'Category' })).toBeNull();
  });

  it('S4: below --medium shows only the 1-tap checkmark on unreviewed rows and hides inline category pills', async () => {
    setMedium(false);
    const tx = TX({ category: null, category_name: null, guess: 0 });
    setupActivity([tx]);

    const { container } = render(<MemoryRouter><Activity /></MemoryRouter>);
    expect(await screen.findByRole('button', { name: 'Mark Blue Bottle looked over' })).toBeInTheDocument();
    expect(container.querySelector('.money-cat-pill')).toBeNull();
  });

  it('D-N4: partner never sees a checkmark button on owner private unreviewed purchases', async () => {
    setViewer({ role: 'partner', name: 'Sam', ownerName: 'Robin' });
    const hiddenUnreviewed = TX({
      id: 't-hidden-new',
      name: 'Surprise',
      merchant_name: null,
      merchant_key: null,
      private: true,
      category: null,
      category_name: null,
      category_hidden: true,
      looked_at: null,
    });
    setupActivity([hiddenUnreviewed]);

    render(<MemoryRouter><Activity /></MemoryRouter>);
    const rowBtn = await screen.findByRole('button', { name: /Surprise/ });
    const rowItem = rowBtn.closest('.money-tx-item');
    expect(within(rowItem).queryByRole('button', { name: /looked over/i })).toBeNull();
    expect(rowItem.querySelector('.money-look-btn')).toBeNull();
    expect(money.patch).not.toHaveBeenCalled();
  });

  it('D-N5: double-tapping checkmark sends only one PATCH while optimistic removal hides the checkmark immediately', async () => {
    const tx = TX();
    setupActivity([tx]);
    let resolvePatch;
    money.patch.mockImplementation(() => new Promise((resolve) => { resolvePatch = resolve; }));

    render(<MemoryRouter><Activity /></MemoryRouter>);
    const lookBtn = await screen.findByRole('button', { name: 'Mark Blue Bottle looked over' });
    fireEvent.click(lookBtn);
    fireEvent.click(lookBtn);

    expect(money.patch).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole('button', { name: 'Mark Blue Bottle looked over' })).toBeNull();

    resolvePatch({ transaction: { ...tx, looked_at: '2026-11-25T10:00:00Z', guess: 0 } });
    expect(await screen.findByRole('button', { name: 'Undo: Looked over → Blue Bottle' })).toBeInTheDocument();
  });

  it('N9: markLooked is optimistic, rolls back on failure, pushes Undo onto the stack, and gates row menu for partner', async () => {
    const tx = TX({ id: 't-opt', guess: 1 });
    setupActivity([tx], { summary: { count: 1, spent: 14.5, income: 0, net: -14.5, unreviewed: 1 } });
    let rejectPatch;
    money.patch.mockImplementationOnce(() => new Promise((_, reject) => {
      rejectPatch = reject;
    }));
    money.post.mockResolvedValue({ restored: 1 });

    render(<MemoryRouter initialEntries={['/?when=month#activity']}><Activity /></MemoryRouter>);
    const lookBtn = await screen.findByRole('button', { name: 'Mark Blue Bottle looked over' });
    fireEvent.click(lookBtn);

    // Optimistic: row checkmark disappears immediately before PATCH resolves
    expect(screen.queryByRole('button', { name: 'Mark Blue Bottle looked over' })).toBeNull();

    // Error rolls back optimistic update and restores checkmark
    rejectPatch(new Error('Network down'));
    expect(await screen.findByRole('alert')).toHaveTextContent('Network down');
    const retryBtn = await screen.findByRole('button', { name: 'Mark Blue Bottle looked over' });

    money.patch.mockResolvedValueOnce({ transaction: { ...tx, looked_at: '2026-11-25T10:00:00Z', guess: 0 } });
    fireEvent.click(retryBtn);
    const undoBtn = await screen.findByRole('button', { name: 'Undo: Looked over → Blue Bottle' });
    fireEvent.click(undoBtn);
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/review/unaccept', { ids: ['t-opt'], guessed: ['t-opt'] }));

    cleanup();
    // R1 + N9: partner fixture private row never shows Looked over (inline or row menu)
    setViewer({ role: 'partner', name: 'Sam', ownerName: 'Robin' });
    const fixtureItems = partnerMoneyActivity.items;
    const privRow = fixtureItems.find((r) => r.private);
    const openRow = fixtureItems.find((r) => !r.private);
    expect(privRow).toBeTruthy();
    expect(openRow).toBeTruthy();
    setupActivity([
      { ...privRow, looked_at: null },
      { ...openRow, looked_at: null },
    ]);
    render(<MemoryRouter><Activity /></MemoryRouter>);
    const privBtn = await screen.findByRole('button', { name: new RegExp(privRow.shown_name) });
    fireEvent.contextMenu(privBtn);
    expect(screen.queryByRole('menuitem', { name: 'Looked over' })).toBeNull();
  });

  it('H1 + N10b: accept pushes named undo rather than replacing stack, export preserves Undo, and category options keep tabIndex=-1', async () => {
    // The file itself is exportCsv.test.jsx's: here a made-up address, so the test
    // needs nothing of how Vitest and jsdom read a Blob between them.
    globalThis.URL.createObjectURL = vi.fn(() => 'blob:x');
    globalThis.URL.revokeObjectURL = vi.fn();
    const tx1 = TX({ id: 't1', looked_at: null });
    const tx2 = TX({
      id: 't2',
      name: 'OTHER SHOP',
      merchant_name: 'Other Shop',
      merchant_key: 'm:other',
      category: 'groceries',
      category_name: 'Groceries',
      looked_at: null,
    });
    setupActivity([tx1, tx2], { needYou: [tx2] });
    money.patch.mockResolvedValue({
      transaction: { ...tx1, category: 'groceries', category_name: 'Groceries', looked_at: '2026-11-25T10:00:00Z' },
      undo: 41,
      offer_rule: null,
    });
    money.post.mockImplementation((path) => {
      if (path === '/review/accept') return Promise.resolve({ accepted: 1, guessed: ['t2'] });
      if (path === '/activity/export') return Promise.resolve({ filename: 'activity.csv', csv: 'a,b\n1,2', count: 2 });
      return Promise.resolve({ restored: 1 });
    });

    render(<MemoryRouter><Activity /></MemoryRouter>);
    fireEvent.click(await screen.findByRole('button', { name: 'Eating out' }));
    const dialog = await screen.findByRole('dialog', { name: 'Category' });
    const opts = within(dialog).getAllByRole('option');
    expect(opts.length).toBeGreaterThan(0);
    for (const opt of opts) expect(opt).toHaveAttribute('tabindex', '-1');

    fireEvent.click(within(dialog).getByRole('option', { name: 'Groceries' }));
    await screen.findByRole('button', { name: 'Undo: Groceries → Blue Bottle' });

    // Accept from need-you stack pushes (count becomes 2 instead of resetting to 1)
    fireEvent.click(screen.getByRole('button', { name: 'Select' }));
    fireEvent.click(screen.getAllByRole('button', { name: /Other Shop/ })[0]);
    fireEvent.click(screen.getByRole('button', { name: 'Accept 1' }));
    const undo2 = await screen.findByRole('button', { name: /Undo: 1 looked over \(2\)/ });

    // Export CSV keeps the stack intact
    fireEvent.click(screen.getByRole('button', { name: 'Download this list as a spreadsheet (CSV)' }));
    await screen.findByText(/Saved 2 purchases as activity\.csv/);
    expect(undo2).toBeInTheDocument();
  });

  it('G5: ?pick=... pre-selects Activity rows into PickBar with named Undo', async () => {
    const t1 = TX({ id: 'pick-1', merchant_name: 'Cafe One' });
    const t2 = TX({ id: 'pick-2', merchant_name: 'Cafe Two' });
    setupActivity([t1, t2]);
    money.post.mockImplementation((path) => {
      if (path === '/transactions/batch/preview') {
        return Promise.resolve({ count: 2, one_shop: false, recurring: false, private: 0, new: 2, tags: [], open_shop: false });
      }
      if (path === '/transactions/batch') return Promise.resolve({ accepted: 2, ids: ['pick-1', 'pick-2'], guessed: [] });
      return Promise.resolve({ restored: 2 });
    });

    render(
      <MemoryRouter initialEntries={['/?show=spending&from=2026-11-20&to=2026-11-20&pick=pick-1,pick-2#activity']}>
        <Activity />
      </MemoryRouter>,
    );

    expect(await screen.findByText(/2 selected/)).toBeInTheDocument();
    fireEvent.click(await screen.findByRole('button', { name: 'Mark 2 looked over' }));
    const undoBtn = await screen.findByRole('button', { name: /Undo: 2 looked over/ });
    expect(undoBtn).toBeInTheDocument();
  });
});
