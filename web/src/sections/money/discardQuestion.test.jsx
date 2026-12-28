/**
 * "Discard changes?" is asked only while something is unsaved (hands-on try, Dec 28 2026): saved
 * while it was up, it stayed and said the change wasn't saved. In both sheets that ask it, a
 * purchase's and a shop's, for every row that can raise it.
 */
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import ShopSheet from './ShopSheet.jsx';
import TransactionSheet from './TransactionSheet.jsx';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), put: vi.fn(), del: vi.fn() } };
});
vi.mock('./faceid.js', async (real) => ({
  ...await real(), useFaceId: () => ({ ready: null, check: () => Promise.resolve() }),
}));

const TX = (over = {}) => ({
  id: 't1', date: '2026-11-02', amount: 64, name: 'CORNER SHOP #10', merchant_name: 'Corner Shop', merchant_key: 'cs',
  kind: 'spend', category: 'groceries', category_name: 'Groceries', category_source: 'you', guess: 0,
  account_name: 'Card', account_mask: '0001', private: false, pending: 0, note: '', shared: 0,
  looked_at: '2026-11-03T10:00:00Z', split: 0, ...over,
});
const SHOP = { key: 'cs', name: 'Corner Shop', bank_name: null, name_id: null, month: '2026-11', total: 20, count: 3, first: '2026-09-04',
  rule: null, purchases: [TX()], merged: [],
  history: Array.from({ length: 12 }, (_, i) => ({ month: `2026-${String(i + 1).padStart(2, '0')}`, spent: 0 })) };
const CATS = [['groceries', 'Groceries'], ['gym', 'Gym']].map(([id, name]) => ({ id, name, kind: 'spend' }));

beforeEach(() => {
  vi.clearAllMocks();
  money.get.mockImplementation((path) => Promise.resolve(
    path === '/categories' ? { items: CATS } : path === '/labels' ? { items: [] }
      : path.startsWith('/shops/') ? SHOP : path.endsWith('/tags') ? { tags: [], items: [], suggested: [] }
        : path.endsWith('/rule') ? { rule: null } : path.endsWith('/repeats') ? { stream: null, others: [] } : TX()));
  const saved = () => Promise.resolve({ transaction: TX(), tags: [], items: [], suggested: [], lines: [], undo: 1, id: 1, changed: 0 });
  money.post.mockImplementation(saved);
  money.patch.mockImplementation(saved);
  money.put.mockImplementation(saved);
});

const question = () => screen.queryByRole('alertdialog', { name: 'Discard changes?' });
const type = (label, value) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
const openRow = async (name) => fireEvent.click(await screen.findByRole('button', { name }));
const press = (name) => fireEvent.click(screen.getByRole('button', { name }));
const settle = () => act(async () => { await new Promise((ok) => { setTimeout(ok, 0); }); });
const purchase = (onClose) => {
  render(<TransactionSheet tx={TX()} onClose={onClose} onChanged={() => {}} />);
  return 'Close purchase';
};
const shop = (onClose) => {
  render(<MemoryRouter><ShopSheet shop={{ key: 'cs', name: 'Corner Shop' }} month="2026-11" onClose={onClose} /></MemoryRouter>);
  return 'Close';
};
const failAll = () => { for (const how of ['post', 'patch', 'put']) money[how].mockRejectedValue(new Error('No connection')); };

// [sheet, row, its button, what is changed, the button that saves it, what the question says]
const ROWS = [
  [purchase, 'name', 'Name, Corner Shop', () => type('Name', 'CS'), 'Save', 'The new name isn’t saved.'],
  [purchase, 'private', 'Private, Off', () => type('Shows as', 'A present'), 'Keep private', 'Making it private isn’t saved.'],
  [purchase, 'repeats', 'Repeats, No', () => type('How often', 'yearly'), 'Save', 'This repeats isn’t saved.'],
  [purchase, 'split', 'Split, No', () => press('Equal shares'), 'Save the split', 'The split isn’t saved.'],
  [purchase, 'tags', /^Tags/, () => type('Add a tag', 'trip'), 'Add', 'The tag you typed isn’t added.'],
  [shop, 'name', 'Name, Corner Shop', () => type('Name', 'CS'), 'Save', 'The new name isn’t saved.'],
  [shop, 'rule', /^Category/, () => type('Always use', 'gym'), 'Make the rule', 'The rule isn’t saved.'],
  [shop, 'tags', 'Tags, None', () => type('Add a tag to all 3', 'trip'), 'Tag all 3', 'The tag you typed isn’t added.'],
  [shop, 'private', 'Private, Off', () => type('Shows as', 'A present'), 'Keep every purchase private', 'Keeping it private isn’t saved.'],
];

describe.each(ROWS)('%o, %s', (sheet, _, row, change, save, words) => {
  const ask = async () => {
    const onClose = vi.fn();
    const close = sheet(onClose);
    await openRow(row);
    await settle();
    change();
    press(close);
    expect(question().textContent).toContain(words);
    return { onClose, close };
  };

  it('goes once the change is saved, and the sheet then closes without asking', async () => {
    const { onClose, close } = await ask();
    press(save);
    await waitFor(() => expect(question()).toBeNull());
    expect(onClose).not.toHaveBeenCalled();
    press(close);
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(question()).toBeNull();
  });

  it('stays, and still says so, when the save fails', async () => {
    const { onClose } = await ask();
    failAll();
    press(save);
    await settle();
    expect(question().textContent).toContain(words);
    expect(onClose).not.toHaveBeenCalled();
  });
});

describe('a note that could not be saved', () => {
  const askNote = async () => {
    const onClose = vi.fn();
    purchase(onClose);
    await openRow('Your note, Add');
    type('Your note', 'Half a note');
    money.patch.mockRejectedValue(new Error('No connection'));
    press('Close purchase');
    await waitFor(() => expect(question()?.textContent).toContain('The note could not be saved.'));
    await settle();      // the question takes the keyboard, so leaving the field tries once more
    return onClose;
  };

  it('the question goes once it is saved, not while the save is on its way', async () => {
    const onClose = await askNote();
    let answer;
    money.patch.mockImplementation(() => new Promise((ok) => { answer = ok; }));
    fireEvent.blur(screen.getByLabelText('Your note'));
    await settle();
    expect(question()).toBeTruthy();
    await act(async () => { answer({ transaction: TX({ note: 'Half a note' }) }); });
    await waitFor(() => expect(question()).toBeNull());
    expect(onClose).not.toHaveBeenCalled();
  });

  it('it goes when the words are put back as they were', async () => {
    await askNote();
    type('Your note', '');
    await waitFor(() => expect(question()).toBeNull());
  });

  it('with a new name too, saving the name leaves it asking about the note alone', async () => {
    await askNote();
    fireEvent.click(within(question()).getByRole('button', { name: 'Keep editing' }));
    await openRow('Name, Corner Shop');
    await settle();
    type('Name', 'CS');
    press('Close purchase');
    expect(question().textContent).toContain('The new name isn’t saved. The note isn’t saved.');
    press('Save');
    await screen.findByText('Back to the bank’s name');      // the answer's name, here
    expect(question().textContent).toContain('The note isn’t saved.');
    expect(question().textContent).not.toContain('name');
  });
});
