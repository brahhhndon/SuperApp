/**
 * Settings › Categories in your own order: "Change the order" swaps the
 * names for the shared drag lists (ArrangeList, no switches and no reset),
 * the categories and each one's subcategories; a drop by the keyboard or a
 * Move button is one POST /categories/order, the screen moves at once, and
 * Undo sends the order back.
 */
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import CategoryOrder from './CategoryOrder.jsx';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() } };
});

const CATS = [
  { id: 'eating_out', name: 'Eating out', kind: 'spend', parent: null },
  { id: 'coffee', name: 'Coffee', kind: 'spend', parent: 'eating_out' },
  { id: 'bars', name: 'Bars', kind: 'spend', parent: 'eating_out' },
  { id: 'groceries', name: 'Groceries', kind: 'spend', parent: null },
  { id: 'shopping', name: 'Shopping', kind: 'spend', parent: null },
  { id: 'bills', name: 'Bills', kind: 'bills', parent: null },
  { id: 'rent', name: 'Rent', kind: 'bills', parent: 'bills' },
];
const PARENTS = CATS.filter((c) => !c.parent);
const tree = (top) => top.flatMap((id) => [CATS.find((c) => c.id === id), ...CATS.filter((c) => c.parent === id)]);

// jsdom lays nothing out; dnd-kit's keyboard needs each row's box.
const ROW = 50;
beforeAll(() => {
  const real = Element.prototype.getBoundingClientRect;
  Element.prototype.getBoundingClientRect = function rect() {
    const row = this.closest?.('.arrange-row');
    const list = this.closest?.('.arrange-list');
    if (!row && !list) return real.call(this);
    const box = (top, height) => ({ x: 0, y: top, top, left: 0, right: 300, bottom: top + height, width: 300, height,
      toJSON() { return this; } });
    if (!row) return box(0, list.children.length * ROW);
    const index = [...row.parentElement.children].indexOf(row);
    const shift = Number(/translate3d\([^,]+,\s*(-?[\d.]+)px/.exec(row.style.transform || '')?.[1] || 0);
    return box(index * ROW + shift, ROW);
  };
  return () => { Element.prototype.getBoundingClientRect = real; };
});

let onChanged;
beforeEach(() => {
  vi.clearAllMocks();
  onChanged = vi.fn();
  money.post.mockImplementation((path, body) => Promise.resolve({
    items: body.parent ? CATS : tree(body.ids.concat(PARENTS.map((p) => p.id).filter((id) => !body.ids.includes(id)))),
    undo: { parent: body.parent || null, ids: body.parent ? ['coffee', 'bars'] : PARENTS.map((p) => p.id) },
  }));
});

const names = (list) => within(list).getAllByRole('listitem').map((li) => li.textContent.trim());
const tick = () => act(() => new Promise((done) => { setTimeout(done, 0); }));

describe('CategoryOrder', () => {
  it('lists the categories, and each one with two or more subcategories, with grips and arrows but no switches', () => {
    render(<CategoryOrder categories={CATS} parents={PARENTS} onChanged={onChanged} />);
    expect(names(screen.getByRole('list', { name: 'Categories' }))).toEqual(['Eating out', 'Groceries', 'Shopping', 'Bills']);
    expect(names(screen.getByRole('list', { name: 'Eating out’s subcategories' }))).toEqual(['Coffee', 'Bars']);
    // Bills has one: nothing to put in order.
    expect(screen.queryByRole('list', { name: 'Bills’s subcategories' })).toBeNull();
    expect(screen.getByRole('button', { name: 'Drag Groceries to reorder' })).toBeTruthy();
    expect(screen.queryAllByRole('switch')).toHaveLength(0);
    expect(screen.queryByRole('button', { name: 'Back to the usual order' })).toBeNull();
    expect(screen.queryByText(/kept on this device/)).toBeNull();
  });

  it('Move up is one save of the level, shown at once, with an Undo that sends the order back', async () => {
    render(<CategoryOrder categories={CATS} parents={PARENTS} onChanged={onChanged} />);
    fireEvent.click(screen.getByRole('button', { name: 'Move Groceries up' }));
    expect(names(screen.getByRole('list', { name: 'Categories' }))).toEqual(['Groceries', 'Eating out', 'Shopping', 'Bills']);
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/categories/order',
      { ids: ['groceries', 'eating_out', 'shopping', 'bills'] }));
    expect(await screen.findByText('Groceries is now number 1 of 4')).toBeTruthy();
    expect(onChanged).toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(money.post).toHaveBeenLastCalledWith('/categories/order',
      { parent: null, ids: ['eating_out', 'groceries', 'shopping', 'bills'] }));
    expect(await screen.findByText('Undone')).toBeTruthy();
  });

  it('a subcategory moves within its category, by the keyboard’s carry', async () => {
    render(<CategoryOrder categories={CATS} parents={PARENTS} onChanged={onChanged} />);
    const grip = screen.getByRole('button', { name: 'Drag Coffee to reorder' });
    grip.focus();
    fireEvent.keyDown(grip, { code: 'Space', key: ' ' });
    await tick();
    fireEvent.keyDown(document.activeElement, { code: 'ArrowDown', key: 'ArrowDown' });
    await tick();
    fireEvent.keyDown(document.activeElement, { code: 'Space', key: ' ' });
    await tick();
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/categories/order',
      { ids: ['bars', 'coffee'], parent: 'eating_out' }));
  });

  it('a refused save puts the order back and says why', async () => {
    money.post.mockRejectedValueOnce(new Error('send the ids of one level’s categories, each once'));
    render(<CategoryOrder categories={CATS} parents={PARENTS} onChanged={onChanged} />);
    fireEvent.click(screen.getByRole('button', { name: 'Move Shopping down' }));
    expect(await screen.findByRole('alert')).toBeTruthy();
    expect(names(screen.getByRole('list', { name: 'Categories' }))).toEqual(['Eating out', 'Groceries', 'Shopping', 'Bills']);
    expect(onChanged).not.toHaveBeenCalled();
  });
});

describe('Settings › Categories', () => {
  it('Change the order shows the lists in place of the names, and Done puts them back', async () => {
    const SET = {
      '/settings': { cushion: '500', payday: 'auto', face_id: 'off' }, '/overview': { accounts: [] },
      '/status': { logins: [], plaid: { ready: true }, vault: { ready: true } }, '/categories': { items: CATS },
      '/heads-up': { items: [] }, '/private-shops': { count: 0, items: [] }, '/face-id': { devices: [] },
      '/rules': { items: [], names: [] }, '/shop-names': { items: [], hidden: 0 }, '/shop-merges': { items: [], hidden: 0 },
      '/tags': { items: [] },
    };
    money.get.mockImplementation((path) => Promise.resolve(SET[path] || {}));
    const { MemoryRouter } = await import('react-router');
    const Settings = (await import('./Settings.jsx')).default;
    render(<MemoryRouter><Settings /></MemoryRouter>);
    const card = await screen.findByRole('region', { name: /^Categories/ });
    const toggle = within(card).getByRole('button', { name: /^Categories/ });
    if (toggle.getAttribute('aria-expanded') === 'false') fireEvent.click(toggle);
    fireEvent.click(within(card).getByRole('button', { name: 'Change the order' }));
    expect(within(card).getByRole('list', { name: 'Categories' })).toBeTruthy();
    expect(within(card).queryByRole('button', { name: 'Add a category' })).toBeNull();
    fireEvent.click(within(card).getByRole('button', { name: 'Done' }));
    expect(within(card).getByRole('button', { name: 'Add a category' })).toBeTruthy();
  });
});
