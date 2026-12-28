/**
 * This Week: the plan and the list it produces.
 *
 * The cook log was always retrospective, so dining could plan a night out and
 * kitchen could only remember a night in. What is asserted here is mostly the
 * decisions that make the feature usable rather than merely present: that an
 * idea with no recipe is first-class, that a meal says how many it is for,
 * and that the week points at the List (ListTab.test.jsx) rather than
 * keeping a second list of its own.
 */
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import WeekTab from './WeekTab.jsx';

const RECIPES = [
  { id: 'r1', title: 'Braised Short Ribs' },
  { id: 'r2', title: 'Cacio e Pepe' },
];

let planned;
let listPayload;
let posted;

function stub() {
  planned = [];
  posted = [];
  listPayload = { items: [], meals: 0, alreadyHave: 0, withoutRecipe: [] };
  globalThis.fetch = vi.fn(async (url, options) => {
    const u = String(url);
    const ok = (payload) => ({ ok: true, status: 200, json: async () => payload });
    if (u.includes('/planned') && options?.method === 'POST') {
      const body = JSON.parse(options.body);
      posted.push(body);
      planned.push({ id: 'p' + planned.length, ...body, title: body.title || 'Braised Short Ribs' });
      return { ok: true, status: 201, json: async () => planned[planned.length - 1] };
    }
    if (u.includes('/planned') && options?.method === 'DELETE') {
      planned = [];
      return { ok: true, status: 204, json: async () => null };
    }
    if (u.includes('/shopping-list')) return ok(listPayload);
    if (u.includes('/planned')) return ok([...planned]);
    throw new Error('unexpected fetch: ' + u);
  });
}

beforeEach(stub);

describe('planning a meal', () => {
  it('plans a recipe by name', async () => {
    const user = userEvent.setup();
    render(<WeekTab recipes={RECIPES} onOpenRecipe={vi.fn()} toast={vi.fn()} />);

    await user.click(screen.getAllByRole('button', { name: '+ add' })[0]);
    await user.type(screen.getByPlaceholderText(/recipe or idea/i), 'braised');
    await user.click(await screen.findByRole('button', { name: 'Braised Short Ribs' }));

    await waitFor(() => expect(posted).toHaveLength(1));
    expect(posted[0].recipeId).toBe('r1');
  });

  it('plans a plain idea, with no recipe at all', async () => {
    // Half of planning a week is "something with the chicken" before a recipe
    // has been picked. Demanding an id at that moment is what makes a meal
    // planner go unused.
    const user = userEvent.setup();
    render(<WeekTab recipes={RECIPES} onOpenRecipe={vi.fn()} toast={vi.fn()} />);

    await user.click(screen.getAllByRole('button', { name: '+ add' })[0]);
    await user.type(screen.getByPlaceholderText(/recipe or idea/i), 'something with the chicken');
    await user.click(await screen.findByRole('button', { name: /plan .* as an idea/i }));

    await waitFor(() => expect(posted).toHaveLength(1));
    expect(posted[0].title).toBe('something with the chicken');
    expect(posted[0].recipeId).toBeUndefined();
  });

  it('shows seven days', async () => {
    render(<WeekTab recipes={RECIPES} onOpenRecipe={vi.fn()} toast={vi.fn()} />);
    await waitFor(() => expect(document.querySelectorAll('.weekday')).toHaveLength(7));
  });

  it('starts the week on Monday, because the shop does', async () => {
    render(<WeekTab recipes={RECIPES} onOpenRecipe={vi.fn()} toast={vi.fn()} />);
    await waitFor(() => expect(document.querySelector('.weekday-name').textContent)
      .toMatch(/^Mon/));
  });
});

describe('the shopping list on the week', () => {
  // The list itself is the List tab; the week says how much there is and goes there.
  it('says how many things there are to buy and opens the List for this week', async () => {
    const user = userEvent.setup();
    const onOpenList = vi.fn();
    listPayload = {
      meals: 2, alreadyHave: 3, withoutRecipe: [],
      items: [{ item: 'short ribs', forMeals: ['Braised Short Ribs', 'Ragu'] }],
    };
    render(<WeekTab recipes={RECIPES} onOpenRecipe={vi.fn()} onOpenList={onOpenList} toast={vi.fn()} />);
    expect(await screen.findByText(/1 thing to buy for these meals, and 3 more already in the pantry/)).toBeTruthy();
    await user.click(screen.getByRole('button', { name: 'Open the list' }));
    expect(onOpenList).toHaveBeenCalledWith(0);
  });

  it('names an idea that has no ingredients to read', async () => {
    // Leaving it silently out is how you reach the shop without the thing you
    // actually planned.
    listPayload = { meals: 1, alreadyHave: 0, withoutRecipe: ['Something with the chicken'], items: [] };
    render(<WeekTab recipes={RECIPES} onOpenRecipe={vi.fn()} toast={vi.fn()} />);
    expect(await screen.findByText(/Something with the chicken/)).toBeTruthy();
  });

  it('tells an empty week to plan something rather than showing a bare zero', async () => {
    render(<WeekTab recipes={RECIPES} onOpenRecipe={vi.fn()} toast={vi.fn()} />);
    expect(await screen.findByText(/nothing planned yet/i)).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Open the list' })).toBeNull();
  });

  it('distinguishes "nothing planned" from "nothing to buy"', async () => {
    // Three meals and an empty list is a good week, not an empty one.
    listPayload = { meals: 3, alreadyHave: 9, withoutRecipe: [], items: [] };
    render(<WeekTab recipes={RECIPES} onOpenRecipe={vi.fn()} toast={vi.fn()} />);
    expect(await screen.findByText(/everything these meals need/i)).toBeTruthy();
    expect(screen.queryByText(/nothing planned yet/i)).toBeNull();
    expect(screen.queryByText(/9 more/i)).toBeNull();
  });
});

describe('servings', () => {
  it('are set when planning', async () => {
    const user = userEvent.setup();
    render(<WeekTab recipes={RECIPES} onOpenRecipe={vi.fn()} toast={vi.fn()} />);
    await user.click(screen.getAllByRole('button', { name: '+ add' })[0]);
    await user.selectOptions(screen.getByLabelText('Servings'), '6');
    await user.type(screen.getByPlaceholderText(/recipe or idea/i), 'braised');
    await user.click(await screen.findByRole('button', { name: 'Braised Short Ribs' }));
    await waitFor(() => expect(posted).toHaveLength(1));
    expect(posted[0]).toMatchObject({ recipeId: 'r1', servings: 6 });
  });

  it('are left off when the recipe is cooked as written', async () => {
    const user = userEvent.setup();
    render(<WeekTab recipes={RECIPES} onOpenRecipe={vi.fn()} toast={vi.fn()} />);
    await user.click(screen.getAllByRole('button', { name: '+ add' })[0]);
    await user.type(screen.getByPlaceholderText(/recipe or idea/i), 'braised');
    await user.click(await screen.findByRole('button', { name: 'Braised Short Ribs' }));
    await waitFor(() => expect(posted).toHaveLength(1));
    expect(posted[0].servings).toBeUndefined();
  });

  it('change on a planned meal', async () => {
    const user = userEvent.setup();
    planned = [{ id: 'p0', date: '2031-09-15', recipeId: 'r1', title: 'Braised Short Ribs', servings: null }];
    const realFetch = globalThis.fetch;
    const patched = [];
    globalThis.fetch = vi.fn(async (url, options) => {
      if (String(url).includes('/planned/p0') && options?.method === 'PATCH') {
        patched.push(JSON.parse(options.body));
        return { ok: true, status: 200, json: async () => ({ ...planned[0], servings: 8 }) };
      }
      return realFetch(url, options);
    });
    vi.setSystemTime(new Date('2031-09-16T09:00:00'));
    try {
      render(<WeekTab recipes={[{ ...RECIPES[0], servings: 4 }, RECIPES[1]]} onOpenRecipe={vi.fn()} toast={vi.fn()} />);
      const pick = await screen.findByLabelText('Servings for Braised Short Ribs');
      expect(pick.value).toBe('');
      expect(screen.getByRole('option', { name: 'Serves 4' })).toBeTruthy();
      await user.selectOptions(pick, '8');
      await waitFor(() => expect(patched).toEqual([{ servings: 8 }]));
      await waitFor(() => expect(screen.getByLabelText('Servings for Braised Short Ribs').value).toBe('8'));
    } finally {
      vi.useRealTimers();
    }
  });
});

describe('taking a dinner off a day', () => {
  it('goes at once, and Undo puts it back as it was', async () => {
    const user = userEvent.setup();
    const day = new Date().toLocaleDateString('en-CA');
    planned = [{ id: 'p1', date: day, recipeId: 'r1', title: 'Braised Short Ribs', note: 'double it', servings: 6 }];
    const toast = vi.fn();
    render(<WeekTab recipes={RECIPES} onOpenRecipe={vi.fn()} toast={toast} />);
    await user.click(await screen.findByRole('button', { name: 'Remove Braised Short Ribs' }));
    await waitFor(() => expect(toast).toHaveBeenCalledWith('Removed Braised Short Ribs', expect.objectContaining({ label: 'Undo' })));
    expect(screen.queryByRole('button', { name: 'Remove Braised Short Ribs' })).toBeNull();
    toast.mock.calls[0][1].run();
    expect(await screen.findByRole('button', { name: 'Remove Braised Short Ribs' })).toBeInTheDocument();
    expect(posted).toEqual([{ date: day, recipeId: 'r1', title: 'Braised Short Ribs', note: 'double it', servings: 6 }]);
  });

  it('comes back when the server refuses', async () => {
    const user = userEvent.setup();
    planned = [{ id: 'p1', date: new Date().toLocaleDateString('en-CA'), recipeId: null, title: 'Tacos' }];
    const answer = globalThis.fetch;
    globalThis.fetch = vi.fn(async (url, options) => (options?.method === 'DELETE'
      ? { ok: false, status: 500, json: async () => ({ error: 'no' }) } : answer(url, options)));
    const toast = vi.fn();
    render(<WeekTab recipes={RECIPES} onOpenRecipe={vi.fn()} toast={toast} />);
    await user.click(await screen.findByRole('button', { name: 'Remove Tacos' }));
    await waitFor(() => expect(toast).toHaveBeenCalled());
    expect(toast.mock.calls[0][1]).toBeUndefined();
    expect(await screen.findByRole('button', { name: 'Remove Tacos' })).toBeInTheDocument();
  });
});

describe('a week containing a clock change', () => {
  /**
   * These pass against the original arithmetic too, and that is worth writing
   * down rather than leaving as an implication.
   *
   * `Today` genuinely was broken by `now + n * 86,400,000` — see
   * `src/shared/dst.test.js`, where reverting the fix fails two tests. This
   * grid was not, and the reason is structural: it anchors on a Monday and the
   * US transition happens at 02:00 on a Sunday, so every date it computes is
   * reached *before* the clocks move. The bug needed a starting point at an
   * arbitrary time of day, and the week grid never has one.
   *
   * The code was hardened anyway — midday anchor, `addDays` instead of
   * millisecond addition — because the safety was accidental, not designed,
   * and a planner that shows Sunday twice is worse than no planner. What these
   * tests pin is the property that matters: seven distinct days, in order,
   * over the range the server is actually asked for.
   */
  function daysShown() {
    return [...document.querySelectorAll('.weekday-name')].map((h) => h.textContent);
  }

  it('shows seven distinct days across the spring-forward', async () => {
    vi.setSystemTime(new Date('2027-03-09T09:00:00-05:00'));   // the week of the 14th
    try {
      render(<WeekTab recipes={RECIPES} onOpenRecipe={vi.fn()} toast={vi.fn()} />);
      await waitFor(() => expect(document.querySelectorAll('.weekday')).toHaveLength(7));
      const shown = daysShown();
      expect(new Set(shown).size).toBe(7);
      expect(shown[0]).toMatch(/^Mon/);
    } finally {
      vi.useRealTimers();
    }
  });

  it('shows seven distinct days across the fall-back', async () => {
    vi.setSystemTime(new Date('2026-10-28T09:00:00-04:00'));   // the week of 1 Nov
    try {
      render(<WeekTab recipes={RECIPES} onOpenRecipe={vi.fn()} toast={vi.fn()} />);
      await waitFor(() => expect(document.querySelectorAll('.weekday')).toHaveLength(7));
      expect(new Set(daysShown()).size).toBe(7);
    } finally {
      vi.useRealTimers();
    }
  });

  it('asks the server for a seven-day range, not six or eight', async () => {
    vi.setSystemTime(new Date('2027-03-09T09:00:00-05:00'));
    try {
      render(<WeekTab recipes={RECIPES} onOpenRecipe={vi.fn()} toast={vi.fn()} />);
      await waitFor(() => expect(globalThis.fetch).toHaveBeenCalled());
      const url = globalThis.fetch.mock.calls
        .map((c) => String(c[0])).find((u) => u.includes('/planned?'));
      const start = new URL(url, 'http://x').searchParams.get('start');
      const end = new URL(url, 'http://x').searchParams.get('end');
      expect(start).toBe('2027-03-08');
      expect(end).toBe('2027-03-14');
    } finally {
      vi.useRealTimers();
    }
  });
});
