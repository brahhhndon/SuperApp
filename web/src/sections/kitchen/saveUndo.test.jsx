/**
 * What the Recipe Box says when something does not work, and what it suggests
 * (review, Dec 24 2026).
 */
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import KitchenApp from './App.jsx';
import { api } from './api.js';
import CookLog from './components/CookLog.jsx';
import CookMode from './components/CookMode.jsx';
import { visible } from './components/CardGrid.jsx';
import WeekTab from './components/WeekTab.jsx';
import { suggestWeeknights, weekSeed } from './suggest.js';
import { namesAnAmount, scaleLine } from './utils.js';

vi.mock('./api.js', () => ({
  api: new Proxy({}, { get: (store, name) => { store[name] ||= vi.fn(async () => []); return store[name]; } }),
}));

const recipe = (id, title, over = {}) => ({ id, title, cat: 'Dinner', status: 'Want to try', fav: false, rating: 0, cuisine: '', protein: '',
  notes: '', swaps: '', tools: [], equipment: [], time: 30, ingredients: '1 onion', instructions: '1. Cook.', url: '', image: '', ...over });

beforeEach(() => {
  vi.clearAllMocks();
  localStorage.clear();
  api.shoppingList.mockResolvedValue({ items: [], meals: 0, alreadyHave: 0, withoutRecipe: [] });
  api.getPantry.mockResolvedValue({});
  api.listPlanned.mockResolvedValue([]);
  api.listRecipes.mockResolvedValue([recipe('r1', 'Miso soup')]);
  globalThis.fetch = vi.fn(async () => ({ ok: true, status: 200, json: async () => ({ days: [] }), headers: new Headers() }));
});
afterEach(() => { vi.useRealTimers(); });

describe('the week’s suggestions', () => {
  const days = [0, 1, 2, 3, 4, 5, 6].map((n) => new Date(2026, 11, 21 + n));
  const recipes = ['a', 'b', 'c', 'd', 'e', 'f'].map((id) => recipe(id, id));
  const ask = (over) => suggestWeeknights({ days, byDate: {}, stripByDate: {}, recipes, pantry: {}, ...over });

  it('never a night that is over', () => {
    expect(ask({ today: '2026-12-24' }).map((p) => p.date)).toEqual(['2026-12-24', '2026-12-25']);
  });

  it('what was planned lately comes last', () => {
    expect(ask({ today: '2026-12-24', recent: ['a', 'b', 'c', 'd'] }).map((p) => (p.recipe || p).id).sort()).toEqual(['e', 'f']);
  });

  it('another week starts somewhere else in the list', () => {
    expect(weekSeed(new Date(2026, 11, 28))).not.toBe(weekSeed(new Date(2026, 11, 21)));
  });
});

describe('a week with no night left', () => {
  it('chooses no day for a dinner, never Monday', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.setSystemTime(new Date(2026, 11, 26, 12));               // Saturday
    render(<WeekTab recipes={[recipe('r1', 'Miso soup')]} planTarget={{ id: 'r1', title: 'Miso soup' }} onOpenRecipe={vi.fn()} toast={vi.fn()} />);
    await act(async () => { await vi.advanceTimersByTimeAsync(50); });
    const monday = screen.queryAllByRole('combobox').some((s) => s.value === '2026-12-21');
    expect(monday).toBe(false);
  });
});

describe('the box', () => {
  it('a refresh that fails keeps the recipes on screen and offers Try again', async () => {
    render(<MemoryRouter><KitchenApp /></MemoryRouter>);
    expect(await screen.findByText('Miso soup')).toBeTruthy();
    api.listRecipes.mockRejectedValue(new Error('No connection'));
    await act(async () => { globalThis.dispatchEvent(new Event('superapp:back')); });
    expect(await screen.findByRole('button', { name: 'Try again' })).toBeTruthy();
    expect(screen.getByText('Miso soup')).toBeTruthy();
  });

  it('finds words apart from each other, ingredients included, titles first', () => {
    const box = [recipe('x', 'Weeknight bowl', { ingredients: '1 lb salmon\n2 tbsp miso' }), recipe('y', 'Miso glazed salmon'), recipe('z', 'Tacos')];
    const none = { q: 'salmon miso', cat: 'All', status: '', sort: 'az' };
    expect(visible(box, none, {}).map((r) => r.id)).toEqual(['y', 'x']);
    expect(visible([...box].reverse(), { ...none, sort: '' }, {}).map((r) => r.id)).toEqual(['y', 'x']);
  });
});

describe('amounts', () => {
  it('scales a second measure with the first, and leaves a package’s size', () => {
    expect(scaleLine('2 cups (240 g) flour', 2)).toBe('4 cups (480 g) flour');
    expect(scaleLine('1 cup plus 2 tablespoons sugar', 2)).toBe('2 cup plus 4 tablespoons sugar');
    expect(scaleLine('2 (14 oz) cans tomatoes', 2)).toBe('4 (14 oz) cans tomatoes');
    expect(scaleLine('1—2 onions', 2)).toBe('2–4 onions');
    // The second measure too, and a line not scaled keeps its own words.
    expect(scaleLine('10 cups (1,200 g) flour', 2)).toBe('20 cups (2400 g) flour');
    expect(scaleLine('1 1⁄2 cups flour', 1)).toBe('1 1⁄2 cups flour');
  });

  it('reads "350 C" as heat, not cups: neither an amount in a step nor scaled with a line', () => {
    for (const step of ['Bake at 350 C until golden', 'Heat to 180C', 'Bake at 175-180 C', 'Bake at 425°F (220 C)']) {
      expect(namesAnAmount(step), step).toBe(false);
    }
    expect(namesAnAmount('Stir in 2 c stock at 80 C')).toBe(true);
    expect(namesAnAmount('Add 1 1/2 C flour')).toBe(true);
    expect(scaleLine('1 cup warm water (43 C)', 2)).toBe('2 cup warm water (43 C)');
    expect(scaleLine('1 cup warm water (40-43 C)', 2)).toBe('2 cup warm water (40-43 C)');
    expect(scaleLine('8 oz stock (1 c)', 2)).toBe('16 oz stock (2 c)');
  });

  it('cook mode says a step’s own amounts are the original’s, only when scaled', async () => {
    expect(namesAnAmount('Add 2 cups stock')).toBe(true);
    expect(namesAnAmount('Bake at 425°F for 12 minutes')).toBe(false);
    render(<CookMode recipe={recipe('r1', 'Soup', { ingredients: '2 cups stock', instructions: '1. Add 2 cups stock.' })} onClose={vi.fn()} />);
    await userEvent.click(screen.getByRole('button', { name: /×\s*2|2×/ }));
    await userEvent.click(screen.getByRole('button', { name: 'Start cooking' }));
    expect(screen.getByText('Amounts in this step are for the original recipe.')).toBeTruthy();
  });
});

describe('the cook log', () => {
  it('that cannot be read says so, never "Not cooked yet", and reads again', async () => {
    api.listCookLog.mockRejectedValueOnce(new Error('No connection')).mockResolvedValue([]);
    render(<CookLog recipeId="r1" recipe={recipe('r1', 'Soup')} />);
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not read the cook log: No connection');
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    await waitFor(() => expect(screen.queryByRole('alert')).toBeNull());
    expect(api.listCookLog).toHaveBeenCalledTimes(2);
  });
});
