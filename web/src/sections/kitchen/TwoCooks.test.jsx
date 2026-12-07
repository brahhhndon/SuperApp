/**
 * Two cooks, one box (Nov 14 2026): a delete with Undo, writes that send only
 * what changed, a pantry edited item by item, and each cook's own marks.
 */

import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import KitchenApp from './App.jsx';
import { api } from './api.js';
import { setViewer } from '../../shared/viewer.js';
import { changedFields, pantryChange } from './edits.js';

vi.mock('./api.js', () => ({
  api: {
    listRecipes: vi.fn(), getPantry: vi.fn(), putPantry: vi.fn(), patchPantry: vi.fn(),
    createRecipe: vi.fn(), updateRecipe: vi.fn(), patchRecipe: vi.fn(), deleteRecipe: vi.fn(),
    listTrash: vi.fn(), restoreRecipe: vi.fn(),
    auditRecipe: vi.fn(), improveRecipe: vi.fn(),
    listCookLog: vi.fn(), addCookLog: vi.fn(), updateCookLog: vi.fn(), deleteCookLog: vi.fn(),
    generateIdeas: vi.fn(), generateComponents: vi.fn(), validateGenerated: vi.fn(), freeProviders: vi.fn(),
    listPlanned: vi.fn(), planMeal: vi.fn(), unplanMeal: vi.fn(), shoppingList: vi.fn(),
  },
}));

const recipe = (over = {}) => ({
  id: 'r1', title: 'Chicken adobo', cat: 'Dinner', status: 'Want to try', fav: false, rating: 0,
  otherRating: 0, otherFav: false, canDelete: true,
  prepTime: 15, cookTime: 45, passiveTime: 0, passiveWhy: '', difficulty: 'Easy', cuisine: 'Filipino',
  protein: 'Chicken', equipment: ['Dutch Oven'], servings: 4,
  ingredients: '2 lb chicken thighs\n1/2 cup soy sauce', instructions: '1. Simmer the chicken in the Dutch oven.',
  notes: '', swaps: '', timeSaver: '', tools: [], url: '', added: 1, steps: [], audits: [],
  ...over,
});

const PANTRY = { veg: ['kale'], protein: [], pantry: ['salt'] };

beforeEach(() => {
  vi.clearAllMocks();
  localStorage.clear();
  history.replaceState(null, '', '/');
  setViewer({ person: 'owner', ownerName: 'Robin' });
  api.listRecipes.mockResolvedValue([recipe()]);
  api.getPantry.mockResolvedValue(PANTRY);
  api.listCookLog.mockResolvedValue([]);
  api.listPlanned.mockResolvedValue([]);
  api.shoppingList.mockResolvedValue({ items: [], withoutRecipe: [] });
  api.patchRecipe.mockImplementation(async (id, changes) => recipe({ id, ...changes }));
});

afterEach(() => setViewer({ person: 'owner' }));

async function openIt(user) {
  render(<MemoryRouter><KitchenApp /></MemoryRouter>);
  await user.click(await screen.findByText('Chicken adobo'));
  await screen.findByRole('button', { name: /close recipe/i });
}

describe('a heart, a star, a status', () => {
  it('sends only the field it changed, never the recipe as loaded', async () => {
    const user = userEvent.setup();
    await openIt(user);
    await user.click(screen.getByRole('button', { name: '♡ Favorite' }));
    await user.click(screen.getByRole('button', { name: '4 stars' }));
    await user.selectOptions(screen.getByRole('combobox', { name: 'Recipe status' }), 'In rotation');
    await waitFor(() => expect(api.patchRecipe).toHaveBeenCalledTimes(3));
    expect(api.patchRecipe.mock.calls).toEqual([
      ['r1', { fav: true }], ['r1', { rating: 4 }], ['r1', { status: 'In rotation' }]]);
    expect(api.updateRecipe).not.toHaveBeenCalled();
  });
});

describe('the edit form', () => {
  it('saves only what was edited, with what it was', async () => {
    const user = userEvent.setup();
    await openIt(user);
    await user.click(screen.getByRole('button', { name: 'Edit' }));
    const notes = await screen.findByLabelText('Notes');
    await user.type(notes, 'Double the sauce');
    await user.click(screen.getByRole('button', { name: 'Save recipe' }));
    await waitFor(() => expect(api.patchRecipe).toHaveBeenCalledTimes(1));
    expect(api.patchRecipe).toHaveBeenCalledWith('r1', { notes: 'Double the sauce' }, { notes: '' });
  });

  it('on a conflict opens again on the fresh recipe with the edit laid over it', async () => {
    const user = userEvent.setup();
    const fresh = recipe({ ingredients: '3 lb chicken thighs (changed in Notion)', notes: '' });
    const conflict = Object.assign(new Error('changed'), { status: 409, body: { fields: ['notes'], recipe: fresh } });
    api.patchRecipe.mockRejectedValueOnce(conflict);
    await openIt(user);
    await user.click(screen.getByRole('button', { name: 'Edit' }));
    await user.type(await screen.findByLabelText('Notes'), 'Mine');
    await user.click(screen.getByRole('button', { name: 'Save recipe' }));
    expect(await screen.findByText(/Changed elsewhere since you opened it/)).toBeTruthy();
    expect(screen.getByLabelText('Ingredients')).toHaveValue('3 lb chicken thighs (changed in Notion)');
    expect(screen.getByLabelText('Notes')).toHaveValue('Mine');
    await user.click(screen.getByRole('button', { name: 'Save recipe' }));
    await waitFor(() => expect(api.patchRecipe).toHaveBeenCalledTimes(2));
    expect(api.patchRecipe.mock.calls[1]).toEqual(['r1', { notes: 'Mine' }, { notes: '' }]);
  });
});

describe('Apply fix', () => {
  // The swap note goes to the shared recipe (and Notion); ratings are each
  // person's own, so the note must not carry whoever pressed it's stars.
  it.each([['owner'], ['partner']])('as the %s, writes the swap without a rating', async (person) => {
    const user = userEvent.setup();
    setViewer({ person, ownerName: 'Robin' });
    api.listRecipes.mockResolvedValue([recipe({
      rating: 2, otherRating: 5, swaps: 'Earlier swap',
      pendingFix: { ingredients: '2 lb chicken thighs\n1/3 cup soy sauce', instructions: '1. Simmer it in the Dutch oven.' },
      pendingFixRequest: 'Less salty', pendingFixNote: 'Less soy',
    })]);
    await openIt(user);
    await user.click(screen.getByRole('button', { name: 'Apply fix' }));
    await waitFor(() => expect(api.patchRecipe).toHaveBeenCalledTimes(1));
    const [, changes] = api.patchRecipe.mock.calls[0];
    expect(changes.swaps).toMatch(/^Earlier swap\n.*: Less salty$/);
    expect(changes.swaps).not.toMatch(/rated|\/5/);
  });
});

describe('delete', () => {
  it('asks nothing, and Undo puts it back', async () => {
    const user = userEvent.setup();
    const confirm = vi.spyOn(window, 'confirm');
    api.deleteRecipe.mockResolvedValue(null);
    api.restoreRecipe.mockResolvedValue(recipe());
    await openIt(user);
    await user.click(screen.getByRole('button', { name: 'Delete' }));
    await waitFor(() => expect(screen.queryByText('Chicken adobo')).toBeNull());
    expect(confirm).not.toHaveBeenCalled();
    await user.click(await screen.findByRole('button', { name: 'Undo' }));
    expect(api.restoreRecipe).toHaveBeenCalledWith('r1');
    expect(await screen.findByText('Chicken adobo')).toBeTruthy();
    confirm.mockRestore();
  });

  it('is not offered on a recipe she may not delete', async () => {
    const user = userEvent.setup();
    api.listRecipes.mockResolvedValue([recipe({ canDelete: false })]);
    await openIt(user);
    expect(screen.queryByRole('button', { name: 'Delete' })).toBeNull();
  });

  it('Recently deleted lists the trash and restores from it', async () => {
    const user = userEvent.setup();
    api.listRecipes.mockResolvedValue([]);
    api.listTrash.mockResolvedValue([{ id: 'r9', title: 'Old soup', deletedAt: '2026-11-13 22:00:00', deletedBy: 'partner' }]);
    api.restoreRecipe.mockResolvedValue(recipe({ id: 'r9', title: 'Old soup' }));
    render(<MemoryRouter><KitchenApp /></MemoryRouter>);
    await user.click(await screen.findByRole('button', { name: 'Recently deleted' }));
    const row = (await screen.findByText('Old soup')).closest('li');
    expect(row.textContent).toMatch(/Partner/);
    await user.click(within(row).getByRole('button', { name: 'Restore' }));
    expect(api.restoreRecipe).toHaveBeenCalledWith('r9');
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Restore' })).toBeNull());
  });
});

describe('each cook her own', () => {
  it('shows the other cook’s rating and favorite under your own', async () => {
    const user = userEvent.setup();
    api.listRecipes.mockResolvedValue([recipe({ rating: 3, otherRating: 5, otherFav: true })]);
    await openIt(user);
    expect(screen.getByText(/Partner: ★★★★★ · ♥ a favorite/)).toBeTruthy();
  });

  it('on her screen the other is the owner', async () => {
    const user = userEvent.setup();
    setViewer({ person: 'partner', ownerName: 'Robin' });
    api.listRecipes.mockResolvedValue([recipe({ otherRating: 2 })]);
    await openIt(user);
    expect(screen.getByText(/Robin: ★★☆☆☆/)).toBeTruthy();
  });

  it('the cook log says who cooked', async () => {
    const user = userEvent.setup();
    api.listCookLog.mockResolvedValue([
      { id: 'c1', recipeId: 'r1', cookedOn: '2026-11-13', cookedDay: '2026-11-13', rating: 5, notes: '', cookedBy: 'partner' },
      { id: 'c2', recipeId: 'r1', cookedOn: '2026-11-10', cookedDay: '2026-11-10', rating: 3, notes: '', cookedBy: 'me' },
    ]);
    await openIt(user);
    expect(await screen.findByText(/Partner cooked/)).toBeTruthy();
    expect(screen.getByText(/You cooked/)).toBeTruthy();
  });
});

describe('the pantry', () => {
  it('sends only the item added or taken off, and shows the list the server answers', async () => {
    const user = userEvent.setup();
    api.patchPantry.mockResolvedValueOnce({ veg: ['kale', 'leeks'], protein: ['tofu', 'spinach'], pantry: ['salt'] });
    render(<MemoryRouter><KitchenApp /></MemoryRouter>);
    await screen.findByText('Chicken adobo');
    await user.click(screen.getByRole('button', { name: /Make something/i }));
    // The first add box on the tab (proteins, as the tab is folded today).
    const add = await screen.findAllByRole('textbox', { name: /add/i });
    await user.type(add[0], 'spinach');
    await user.click(within(add[0].parentElement).getByRole('button', { name: 'Add' }));
    await waitFor(() => expect(api.patchPantry).toHaveBeenCalledTimes(1));
    expect(api.patchPantry).toHaveBeenCalledWith({ add: { protein: ['spinach'] }, remove: {} });
    expect(api.putPantry).not.toHaveBeenCalled();
    expect(await screen.findByRole('button', { name: 'Remove tofu' })).toBeTruthy();   // the other phone's, from the answer
  });
});

describe('edits.js', () => {
  it('finds only the fields that changed, blank and zero being the same', () => {
    const base = recipe({ prepTime: null, notes: 'a', tools: '' });
    const out = changedFields(base, { ...base, prepTime: 0, tools: [], notes: 'b', equipment: ['Dutch Oven'] });
    expect(out).toEqual({ changes: { notes: 'b' }, was: { notes: 'a' }, any: true });
    expect(changedFields(base, { ...base }).any).toBe(false);
  });

  it('turns two pantries into what was added and taken off', () => {
    expect(pantryChange({ veg: ['kale', 'leeks'], protein: [], pantry: [] },
      { veg: ['leeks', 'spinach'], protein: [], pantry: [] }))
      .toEqual({ add: { veg: ['spinach'] }, remove: { veg: ['kale'] }, any: true });
  });
});

describe('the cook log, for the partner', () => {
  it('offers Edit and Delete only on the cooks she logged (review, Nov 15)', async () => {
    setViewer({ person: 'partner', ownerName: 'Robin' });
    api.listCookLog.mockResolvedValue([
      { id: 'l2', cookedBy: 'partner', cookedDay: '2026-11-13', rating: 5, notes: 'hers' },
      { id: 'l1', cookedBy: 'me', cookedDay: '2026-11-12', rating: 3, notes: 'his' },
    ]);
    const user = userEvent.setup();
    await openIt(user);
    const his = (await screen.findByText(/Robin cooked/)).closest('.cooklog-entry');
    const hers = screen.getByText(/You cooked/).closest('.cooklog-entry');
    expect(within(his).queryByRole('button', { name: 'Delete' })).toBeNull();
    expect(within(his).queryByRole('button', { name: 'Edit' })).toBeNull();
    expect(within(hers).getByRole('button', { name: 'Delete' })).toBeTruthy();
    expect(within(hers).getByRole('button', { name: 'Edit' })).toBeTruthy();
  });
});

describe('long calls and the list as it is now (review, Nov 15)', () => {
  it('a heart tapped on another recipe while an audit runs is still there after it', async () => {
    api.listRecipes.mockResolvedValue([recipe(), recipe({ id: 'r2', title: 'Salmon bowls' })]);
    let finish;
    api.auditRecipe.mockImplementation(() => new Promise((resolve) => { finish = resolve; }));
    const user = userEvent.setup();
    await openIt(user);
    await user.click(screen.getByRole('button', { name: /Audit with/ }));
    await user.click(screen.getByRole('button', { name: /close recipe/i }));
    const salmon = (await screen.findByText('Salmon bowls')).closest('article, li, div.card, .card') || document.body;
    await user.click(within(salmon).getAllByRole('button', { name: 'Mark as favorite' }).at(-1));
    await waitFor(() => expect(api.patchRecipe).toHaveBeenCalledWith('r2', { fav: true }));
    await act(async () => { finish(recipe({ audits: [{ provider: 'groq', ok: true, note: '' }] })); });
    expect(screen.getAllByRole('button', { name: 'Remove favorite' })).toHaveLength(1);
  });

  it('a star given while a proposed fix waits keeps the fix', async () => {
    api.auditRecipe.mockResolvedValue(recipe({
      audits: [{ provider: 'groq', ok: false, note: 'Name the pan.' }],
      pendingFix: { ingredients: '2 lb chicken thighs', instructions: '1. Simmer it in the Dutch oven, covered.' },
      pendingFixNote: 'Name the pan',
    }));
    const user = userEvent.setup();
    await openIt(user);
    await user.click(screen.getByRole('button', { name: /Audit with/ }));
    await screen.findByRole('button', { name: 'Apply fix' });
    await user.click(screen.getByRole('button', { name: '4 stars' }));
    await waitFor(() => expect(api.patchRecipe).toHaveBeenCalledWith('r1', { rating: 4 }));
    expect(screen.getByRole('button', { name: 'Apply fix' })).toBeTruthy();
  });
});

describe("the Box's own actions (Nov 24)", () => {
  it('Pick one sits beside + Add and opens a recipe; nothing is fixed over the recipes', async () => {
    const user = userEvent.setup();
    const { container } = render(<MemoryRouter><KitchenApp /></MemoryRouter>);
    const pick = await screen.findByRole('button', { name: 'Pick one for me' });
    expect(pick.closest('.searchrow')).toBeTruthy();
    expect(container.querySelector('.footbar')).toBeNull();
    await user.click(pick);
    expect(await screen.findByRole('button', { name: /close recipe/i })).toBeInTheDocument();
  });
});
