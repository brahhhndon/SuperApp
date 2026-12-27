/** One dinner for tonight, on Today (usability review, Dec 27 2026). */
import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { api } from '../sections/kitchen/api.js';
import DinnerCard from './DinnerCard.jsx';
import Today from './Today.jsx';

const recipe = (id, title) => ({ id, title, cat: 'Dinner', status: 'Want to try', prepTime: 10, cookTime: 20, ingredients: '1 onion\n2 carrots' });
const NIGHT = new Date(2026, 11, 28, 17);

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'], now: NIGHT });
  localStorage.clear();
  vi.spyOn(api, 'listRecipes').mockResolvedValue([recipe('a', 'Miso soup'), recipe('b', 'Tacos')]);
  vi.spyOn(api, 'getPantry').mockResolvedValue({ veg: ['onion'], protein: [], pantry: [] });
  vi.spyOn(api, 'listPlanned').mockResolvedValue([]);
  vi.spyOn(api, 'planMeal').mockResolvedValue({ id: 7 });
  vi.spyOn(api, 'unplanMeal').mockResolvedValue(null);
});
afterEach(() => { vi.restoreAllMocks(); vi.useRealTimers(); });

function card() {
  const say = vi.fn();
  const onChanged = vi.fn(async () => {});
  const view = render(<MemoryRouter><DinnerCard date="2026-12-28" say={say} onChanged={onChanged} /></MemoryRouter>);
  return { say, onChanged, user: userEvent.setup(), ...view };
}
const title = async () => (await screen.findByRole('link')).textContent;

describe('the card', () => {
  it('offers one with its time and what to buy, and saves nothing by itself', async () => {
    const { user } = card();
    const first = await title();
    expect(screen.getByText('30m start to finish · 1 thing to buy')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Another' }));
    expect(await title()).not.toBe(first);
    expect(api.planMeal).not.toHaveBeenCalled();
  });

  it('Cook this tonight plans it once, and Undo takes it off', async () => {
    const { user, say, onChanged } = card();
    const first = await title();
    await user.dblClick(screen.getByRole('button', { name: 'Cook this tonight' }));
    expect(api.planMeal).toHaveBeenCalledWith({ date: '2026-12-28', recipeId: first === 'Tacos' ? 'b' : 'a', title: first });
    await waitFor(() => expect(onChanged).toHaveBeenCalled());
    const [text, undo] = say.mock.calls[0];
    expect(text).toBe(`${first} is on for tonight`);
    await act(async () => { await undo(); });
    expect(api.unplanMeal).toHaveBeenCalledWith(7);
  });

  it('a refusal is said on the card', async () => {
    api.planMeal.mockRejectedValue(new Error('No network'));
    const { user, say } = card();
    await title();
    await user.click(screen.getByRole('button', { name: 'Cook this tonight' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('No network');
    expect(say).not.toHaveBeenCalled();
  });

  it('Not tonight hides it for the day, and Undo brings it back', async () => {
    const { user, say, unmount } = card();
    await title();
    await user.click(screen.getByRole('button', { name: 'Not tonight' }));
    expect(screen.queryByRole('heading')).toBeNull();
    act(() => say.mock.calls[0][1]());
    expect(await title()).toBeTruthy();
    await user.click(screen.getByRole('button', { name: 'Not tonight' }));
    unmount();
    card();
    await new Promise((done) => { setTimeout(done, 20); });
    expect(screen.queryByRole('heading')).toBeNull();
  });

  it('draws nothing when the recipes cannot be read', async () => {
    api.listRecipes.mockRejectedValue(new Error('offline'));
    const { container } = card();
    await new Promise((done) => { setTimeout(done, 20); });
    expect(container.textContent).toBe('');
  });
});

describe('when Today offers one', () => {
  const EMPTY = { dining: { planned: null, block: null }, kitchen: { meals: [] }, city: { saved: [] }, trip: { stops: [] } };
  const today = async (over = {}) => {
    vi.stubGlobal('fetch', vi.fn(async (url) => ({
      ok: true, status: 200, json: async () => ({ date: String(url).split('?')[0].split('/').pop(), ...EMPTY, ...over }),
    })));
    render(<MemoryRouter><Today /></MemoryRouter>);
    await screen.findByRole('heading', { name: 'Today' });
    await new Promise((done) => { setTimeout(done, 150); });
    return screen.queryByRole('heading', { name: 'Dinner tonight?' });
  };
  afterEach(() => { vi.unstubAllGlobals(); });

  it('on a day with no dinner in it', async () => {
    await today();
    expect(await screen.findByRole('heading', { name: 'Dinner tonight?' })).toBeInTheDocument();
  });

  it.each([
    ['a meal is planned', { kitchen: { meals: [{ id: 1, title: 'Soup' }] } }],
    ['there is a night out', { dining: { planned: { id: 1, name: 'Lilia', status: 'planned' }, block: null } }],
    ['the evening is marked busy', { dining: { planned: null, block: { type: 'busy', label: '' } } }],
    ['there is a trip', { trip: { name: 'Rome', stops: [{ id: 's', name: 'Lunch' }] } }],
    ['a section could not be read', { errors: { dining: 'locked' } }],
  ])('not when %s', async (_, over) => { expect(await today(over)).toBeNull(); });

  it.each([21, 0, 4])('not at %i:00', async (hour) => {
    vi.setSystemTime(new Date(2026, 11, 28, hour));
    expect(await today()).toBeNull();
  });
});
