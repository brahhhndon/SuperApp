import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import RecipeCover from './components/RecipeCover.jsx';
import WeekTab from './components/WeekTab.jsx';
import { suggestWeeknights } from './suggest.js';
import CookMode from './components/CookMode.jsx';
import { addDays, iso } from './week.js';
import { __testing as timerStore } from '../../shared/store/timers.js';
import { __testing as shortcutStore, installShortcuts, setSingleKey } from '../../shared/shortcuts.js';
import partnerWeekStrip from '../../test/fixtures/partner-week-strip.json';

const RECIPES = [
  {
    id: 'r1',
    title: 'Braised Short Ribs',
    cat: 'Dinner',
    cuisine: 'French',
    fav: true,
    rating: 5,
    ingredients: '2 lb short ribs\n1 onion',
    instructions: '1. Sear ribs.\n2. Braise 2 hours.',
  },
  {
    id: 'r2',
    title: 'Cacio e Pepe',
    cat: 'Dinner',
    cuisine: 'Italian',
    fav: false,
    rating: 4,
    ingredients: '12 oz pasta\n2 oz pecorino',
    instructions: '1. Boil pasta for 8 minutes.\n2. Toss with cheese.',
  },
  {
    id: 'r3',
    title: 'Miso Glazed Salmon',
    cat: 'Dinner',
    cuisine: 'Japanese',
    fav: false,
    rating: 3,
    ingredients: '2 salmon fillets\n2 tbsp miso',
    instructions: '1. Broil salmon for 10 minutes.',
  },
  {
    id: 'r4',
    title: 'Lemon Herb Chicken',
    cat: 'Dinner',
    cuisine: 'Mediterranean',
    fav: true,
    rating: 4,
    ingredients: '2 lb chicken thighs\n1 lemon\n1 onion',
    instructions: '1. Sear the chicken thighs.\n2. Roast for 25 minutes.',
  },
];

const PANTRY = {
  veg: ['onion', 'lemon'],
  protein: ['chicken thighs', 'short ribs'],
  pantry: ['miso'],
};

describe('Wave C RecipeCover', () => {
  it('renders deterministic SVG offline with no imageUrl', () => {
    const first = render(<RecipeCover recipe={RECIPES[0]} variant="card" />);
    const coverA = first.container.querySelector('.recipe-cover');
    const svgA = first.container.querySelector('svg[aria-hidden="true"]');
    expect(coverA).toBeTruthy();
    expect(svgA).toBeTruthy();
    expect(first.container.querySelector('img')).toBeNull();
    const htmlA = svgA.innerHTML;
    const toneA = [...coverA.classList].find((c) => c.startsWith('recipe-cover-tone-'));
    first.unmount();

    const second = render(<RecipeCover recipe={RECIPES[0]} variant="card" />);
    expect(second.container.querySelector('.recipe-cover').className).toContain(toneA);
    expect(second.container.querySelector('svg[aria-hidden="true"]').innerHTML).toBe(htmlA);
  });

  it('renders lazy img for valid imageUrl and falls back cleanly on error', () => {
    const { container } = render(
      <RecipeCover
        recipe={{ ...RECIPES[1], imageUrl: 'https://example.com/cacio.jpg' }}
        variant="detail"
      />,
    );
    const img = container.querySelector('img.recipe-cover-img');
    expect(img).toBeTruthy();
    expect(img.getAttribute('loading')).toBe('lazy');
    expect(img.classList.contains('is-loaded')).toBe(false);

    fireEvent.load(img);
    expect(img.classList.contains('is-loaded')).toBe(true);

    fireEvent.error(img);
    expect(container.querySelector('img')).toBeNull();
    expect(container.querySelector('svg[aria-hidden="true"]')).toBeTruthy();
  });

  it('upgrades http:// recipe photos to https:// and notifies on load failure (N5)', () => {
    const onPhotoError = vi.fn();
    const { container } = render(
      <RecipeCover
        recipe={{ ...RECIPES[1], imageUrl: 'http://example.com/cacio.jpg' }}
        variant="detail"
        onPhotoError={onPhotoError}
      />,
    );
    const img = container.querySelector('img.recipe-cover-img');
    expect(img).toBeTruthy();
    expect(img.getAttribute('src')).toBe('https://example.com/cacio.jpg');
    fireEvent.error(img);
    expect(container.querySelector('img')).toBeNull();
    expect(onPhotoError).toHaveBeenCalledWith('http://example.com/cacio.jpg');
  });
});

describe('Wave C WeekTab calendar awareness, shuffler, and tap plan', () => {
  const FIXED_WEEK_START = new Date('2026-11-23T12:00:00');
  const DAYS = Array.from({ length: 7 }, (_, i) => addDays(FIXED_WEEK_START, i));
  let planned;
  let posted;
  let stripDays;

  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.setSystemTime(new Date('2026-11-23T12:00:00'));
    planned = [];
    posted = [];
    stripDays = [
      { date: iso(DAYS[0]), has_dining: false, has_trip: false, has_event: false },
      {
        date: iso(DAYS[1]),
        has_dining: true,
        dining_label: 'Don Angie',
        dining_time: '19:30',
        dining_locked: false,
        has_trip: false,
        has_event: false,
      },
      {
        date: iso(DAYS[2]),
        has_dining: true,
        dining_label: 'Busy',
        dining_time: null,
        dining_locked: true,
        has_trip: false,
        has_event: false,
      },
      {
        date: iso(DAYS[3]),
        has_dining: false,
        has_trip: true,
        trip_stops: 3,
        has_event: true,
        event_count: 2,
      },
      { date: iso(DAYS[4]), has_dining: false, has_trip: false, has_event: false },
      { date: iso(DAYS[5]), has_dining: false, has_trip: false, has_event: false },
      { date: iso(DAYS[6]), has_dining: false, has_trip: false, has_event: false },
    ];

    globalThis.fetch = vi.fn(async (url, options) => {
      const u = String(url);
      const ok = (payload, status = 200) => ({
        ok: true,
        status,
        json: async () => payload,
      });
      if (u.includes('/api/week-strip')) {
        return ok({ start: iso(DAYS[0]), end: iso(DAYS[6]), days: stripDays });
      }
      if (u.includes('/planned/') && options?.method === 'DELETE') {
        const id = u.split('/planned/')[1];
        const idx = planned.findIndex((p) => p.id === id);
        if (idx >= 0) planned.splice(idx, 1);
        return { ok: true, status: 204, json: async () => null };
      }
      if (u.includes('/planned') && options?.method === 'POST') {
        const body = JSON.parse(options.body);
        posted.push(body);
        const created = { id: `p-${planned.length + 1}`, ...body };
        planned.push(created);
        return ok(created, 201);
      }
      if (u.includes('/shopping-list')) {
        return ok({ items: [], meals: planned.length, alreadyHave: 0, withoutRecipe: [] });
      }
      if (u.includes('/planned')) {
        return ok(planned);
      }
      throw new Error(`unexpected fetch: ${u}`);
    });
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it('renders Date Night, partner-safe Busy, Trip, and NYC chips from week-strip', async () => {
    render(<WeekTab recipes={RECIPES} pantry={PANTRY} onOpenRecipe={vi.fn()} toast={vi.fn()} />);

    expect(await screen.findByText('7:30pm · Don Angie')).toBeInTheDocument();
    const busyChip = screen.getByText('Busy');
    expect(busyChip).toHaveClass('week-ctx-chip', 'is-busy');
    expect(busyChip).not.toHaveClass('is-dining');
    expect(screen.getByText('Trip · 3 stops')).toBeInTheDocument();
    expect(screen.getByText('2 NYC events')).toBeInTheDocument();
  });

  it('the shelf does not default to an evening the calendar has taken', async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    stripDays[0] = { ...stripDays[0], has_block: true };
    render(<WeekTab recipes={RECIPES} pantry={PANTRY} onOpenRecipe={vi.fn()} toast={vi.fn()} />);
    await screen.findByText('7:30pm · Don Angie');
    await user.click(screen.getByRole('button', { name: 'Quick-plan shelf' }));
    expect(screen.getByLabelText('Add to day for Braised Short Ribs').value).toBe(iso(DAYS[4]));
  });

  it('hides Date Night wording on partner-locked surprise nights using partner-week-strip fixture', async () => {
    const locked = partnerWeekStrip.days.find((d) => d.dining_locked);
    expect(locked).toBeTruthy();
    stripDays = DAYS.map((day, idx) => (idx === 1 ? { ...locked, date: iso(day) } : { date: iso(day) }));

    render(<WeekTab recipes={RECIPES} pantry={PANTRY} onOpenRecipe={vi.fn()} toast={vi.fn()} />);

    const busyChip = await screen.findByText('Busy');
    expect(busyChip).toHaveClass('week-ctx-chip', 'is-busy');
    expect(busyChip).not.toHaveClass('is-dining');
    const dayText = busyChip.closest('.weekday').textContent.toLowerCase();
    expect(dayText).not.toContain('date night');
    expect(dayText).not.toContain('dinner');
    expect(dayText).not.toContain('surprise');
  });

  it('suggests open weeknights deterministically (dinners only), rotates on seed/Shuffle, and supports Undo on Accept plan', async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const toast = vi.fn();
    const mixedRecipes = [
      ...RECIPES,
      { id: 'r-cookie', title: 'Chocolate Chip Cookies', cat: 'Dessert', status: 'In rotation', fav: true, rating: 5, ingredients: 'flour' },
      { id: 'r-drink', title: 'Espresso Martini', cat: 'Drinks', status: 'In rotation', fav: true, rating: 5, ingredients: 'espresso' },
      { id: 'r-retired', title: 'Retired Stew', cat: 'Dinner', status: 'Retired', fav: true, rating: 5, ingredients: 'beef' },
    ];
    const stripByDate = Object.fromEntries(stripDays.map((d) => [d.date, d]));
    const firstSeed = suggestWeeknights({
      days: DAYS,
      byDate: {},
      stripByDate,
      recipes: mixedRecipes,
      pantry: PANTRY,
      seed: 0,
    });
    const nextSeed = suggestWeeknights({
      days: DAYS,
      byDate: {},
      stripByDate,
      recipes: mixedRecipes,
      pantry: PANTRY,
      seed: 1,
    });
    // Tue (Don Angie), Wed (Busy), and Thu (Trip) are skipped; only Mon & Fri are open.
    expect(firstSeed.map((s) => s.date)).toEqual([iso(DAYS[0]), iso(DAYS[4])]);
    expect(firstSeed.map((s) => s.recipe.id).every((id) => !id.startsWith('r-cookie') && !id.startsWith('r-drink') && id !== 'r-retired')).toBe(true);
    expect(firstSeed[0].recipe.id).not.toBe(firstSeed[1].recipe.id);
    expect(nextSeed[0].recipe.id).not.toBe(firstSeed[0].recipe.id);

    render(<WeekTab recipes={mixedRecipes} pantry={PANTRY} onOpenRecipe={vi.fn()} toast={toast} />);
    await screen.findByText('7:30pm · Don Angie');

    await user.click(screen.getByRole('button', { name: 'Suggest weeknights' }));
    const bar = await screen.findByRole('region', { name: 'Suggested weeknights' });
    const monRow = within(bar).getByText(/Mon 23/).closest('li');
    const beforeTitle = monRow.querySelector('.week-suggest-recipe').textContent;

    await user.click(within(monRow).getByRole('button', { name: 'Shuffle Mon' }));
    const afterTitle = monRow.querySelector('.week-suggest-recipe').textContent;
    expect(afterTitle).not.toBe(beforeTitle);

    await user.click(within(bar).getByRole('button', { name: 'Accept plan' }));
    await waitFor(() => expect(posted).toHaveLength(2));
    expect(posted.map((p) => p.date)).toEqual([iso(DAYS[0]), iso(DAYS[4])]);
    expect(posted[0].title).toBe(afterTitle);
    await waitFor(() => expect(screen.queryByRole('region', { name: 'Suggested weeknights' })).toBeNull());

    // C7: Undo toast restores previous state by deleting the created planned meals.
    const [, undoAction] = toast.mock.calls.at(-1);
    expect(undoAction?.label).toBe('Undo');
    await act(async () => { await undoAction.run(); });
    expect(planned).toHaveLength(0);
  });

  it('plans from the Quick-plan shelf via tap without focusable grips, excludes desserts/drinks, resets default day, and blocks suggestions on strip error', async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const withDessert = [
      ...RECIPES,
      { id: 'r-cookie', title: 'Chocolate Chip Cookies', cat: 'Dessert', status: 'In rotation', fav: true, rating: 5, ingredients: 'flour' },
    ];
    const { rerender } = render(
      <WeekTab recipes={withDessert} pantry={PANTRY} onOpenRecipe={vi.fn()} toast={vi.fn()} />,
    );
    await screen.findByText('7:30pm · Don Angie');

    await user.click(screen.getByRole('button', { name: 'Quick-plan shelf' }));
    const shelf = screen.getByRole('region', { name: 'Quick-plan shelf' });
    expect(within(shelf).queryByText('Chocolate Chip Cookies')).toBeNull();

    // C-N2: grips stay out of tab order & accessibility tree.
    const grips = [...shelf.querySelectorAll('.week-shelf-grip')];
    expect(grips.length).toBeGreaterThan(0);
    grips.forEach((grip) => {
      expect(grip).toHaveAttribute('tabindex', '-1');
      expect(grip).toHaveAttribute('aria-hidden', 'true');
    });

    const select = within(shelf).getByLabelText('Add to day for Braised Short Ribs');
    expect(select.value).toBe(iso(DAYS[0]));
    const card = select.closest('.week-shelf-card');

    await user.selectOptions(select, iso(DAYS[4]));
    await user.click(within(card).getByRole('button', { name: 'Plan' }));

    await waitFor(() => expect(posted).toHaveLength(1));
    expect(posted[0]).toEqual({
      date: iso(DAYS[4]),
      recipeId: 'r1',
      title: 'Braised Short Ribs',
    });

    // C-N3: 1 dinner disables Shuffle; 0 dinners shows distinct empty reason.
    const singleDinner = [RECIPES[0], { id: 'r-cookie', title: 'Cookies', cat: 'Dessert', fav: true, rating: 5 }];
    rerender(<WeekTab recipes={singleDinner} pantry={PANTRY} onOpenRecipe={vi.fn()} toast={vi.fn()} />);
    await user.click(screen.getByRole('button', { name: 'Suggest weeknights' }));
    expect(await screen.findByRole('button', { name: 'Shuffle Mon' })).toBeDisabled();

    rerender(<WeekTab recipes={[{ id: 'r-ret', title: 'Old Dish', cat: 'Dinner', status: 'Retired' }]} pantry={PANTRY} onOpenRecipe={vi.fn()} toast={vi.fn()} />);
    await user.click(screen.getByRole('button', { name: 'Suggest weeknights' }));
    expect(await screen.findByText('No dinner recipes available to suggest.')).toBeInTheDocument();

    // C6: week-strip section error shows alert and pauses Suggest weeknights.
    const prevFetch = globalThis.fetch;
    globalThis.fetch = vi.fn(async (url, options) => {
      if (String(url).includes('/api/week-strip')) {
        return {
          ok: true,
          status: 200,
          json: async () => ({ start: iso(DAYS[0]), end: iso(DAYS[6]), days: stripDays, errors: { dining: 'down' } }),
        };
      }
      return prevFetch(url, options);
    });
    rerender(<WeekTab recipes={RECIPES} pantry={PANTRY} onOpenRecipe={vi.fn()} toast={vi.fn()} />);
    await user.click(screen.getByRole('button', { name: 'Next week' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Date Night could not be read');
    expect(screen.getByRole('button', { name: 'Suggest weeknights' })).toBeDisabled();
  });
});

describe('Wave C CookMode desktop 3-pane workbench', () => {
  const originalMatchMedia = window.matchMedia;
  let uninstallShortcuts = () => {};

  beforeEach(() => {
    globalThis.localStorage.clear();
    timerStore.reset();
    shortcutStore.reset();
    uninstallShortcuts = installShortcuts(document);
    globalThis.fetch = vi.fn(async () => ({ ok: true, status: 200, json: async () => ({}) }));
    window.matchMedia = vi.fn((query) => ({
      matches: query === '(width >= 1200px)' || query === '(min-width: 1200px)',
      media: query,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    }));
  });

  afterEach(() => {
    uninstallShortcuts();
    shortcutStore.reset();
    if (originalMatchMedia === undefined) delete window.matchMedia;
    else window.matchMedia = originalMatchMedia;
    vi.restoreAllMocks();
  });

  it('renders 3-pane workbench and routes Space / Shift+Space / arrows through shortcuts.js', async () => {
    const user = userEvent.setup();
    render(<CookMode recipe={RECIPES[3]} onClose={vi.fn()} />);

    await user.click(screen.getByRole('button', { name: 'Start cooking' }));

    const workbench = document.querySelector('.cook-workbench');
    expect(workbench).toBeInTheDocument();
    expect(document.querySelector('.cook-pane-ingredients')).toBeInTheDocument();
    expect(document.querySelector('.cook-stage')).toBeInTheDocument();
    expect(document.querySelector('.cook-pane-timers')).toBeInTheDocument();

    const stepEl = screen.getByText('Sear the chicken thighs.');
    expect(stepEl).toHaveClass('cook-step');
    expect(stepEl.parentElement).toHaveClass('cook-body');

    act(() => {
      document.dispatchEvent(new KeyboardEvent('keydown', { key: ' ', bubbles: true, cancelable: true }));
    });
    expect(screen.getByText('Step 2 of 2')).toBeInTheDocument();
    expect(screen.getByText('Roast for 25 minutes.')).toBeInTheDocument();

    act(() => {
      document.dispatchEvent(new KeyboardEvent('keydown', { key: ' ', shiftKey: true, bubbles: true, cancelable: true }));
    });
    expect(screen.getByText('Step 1 of 2')).toBeInTheDocument();

    const nextBtn = screen.getByRole('button', { name: 'Next ›' });
    act(() => {
      nextBtn.dispatchEvent(new KeyboardEvent('keydown', { key: ' ', bubbles: true, cancelable: true }));
    });
    expect(screen.getByText('Step 1 of 2')).toBeInTheDocument();

    fireEvent.keyDown(nextBtn, { key: 'ArrowRight' });
    expect(screen.getByText('Step 2 of 2')).toBeInTheDocument();

    setSingleKey(false);
    fireEvent.keyDown(nextBtn, { key: 'ArrowLeft' });
    expect(screen.getByText('Step 2 of 2')).toBeInTheDocument();

    const input = document.createElement('input');
    document.body.append(input);
    try {
      setSingleKey(true);
      act(() => {
        input.dispatchEvent(new KeyboardEvent('keydown', { key: ' ', bubbles: true, cancelable: true }));
      });
      expect(screen.getByText('Step 2 of 2')).toBeInTheDocument();
    } finally {
      input.remove();
    }
  });
});
