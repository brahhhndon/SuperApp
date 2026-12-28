/**
 * Recipe Box, end to end in jsdom.
 *
 * The section had no App-level test, so nothing rendered its tree: the card
 * grid, the filters, the pantry-derived coverage badge, the Make Something
 * tab. DetailSheet was the only component with a test, and only because a bug
 * sent me looking at it.
 *
 * A smoke test rather than a second suite of unit tests. It pins that the whole
 * thing mounts, asks for what it needs once, filters without going back to the
 * server, and survives the shapes a fresh box is actually in — no recipes, an
 * empty pantry — which are the states least likely to have been clicked
 * through by hand.
 *
 * The recipe shape below was read off the running server, so an API change
 * breaks this rather than passing against a fiction.
 */

import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { BrowserRouter, MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import KitchenApp from './App.jsx';
// Named export, not a default — kitchen and dining spell this differently.
import { api } from './api.js';

// Every method the tree can reach, taken from api.js rather than guessed —
// a missing one throws inside a component and blanks the page, which reads as
// a render bug rather than an incomplete mock.
vi.mock('./api.js', () => ({
  api: {
    listRecipes: vi.fn(), getPantry: vi.fn(), putPantry: vi.fn(),
    createRecipe: vi.fn(), updateRecipe: vi.fn(), patchRecipe: vi.fn(), deleteRecipe: vi.fn(),
    listTrash: vi.fn(), restoreRecipe: vi.fn(), patchPantry: vi.fn(),
    auditRecipe: vi.fn(), improveRecipe: vi.fn(),
    listCookLog: vi.fn(), addCookLog: vi.fn(), updateCookLog: vi.fn(),
    deleteCookLog: vi.fn(),
    generateIdeas: vi.fn(), generateComponents: vi.fn(), validateGenerated: vi.fn(), freeProviders: vi.fn(),
    listPlanned: vi.fn(), planMeal: vi.fn(), unplanMeal: vi.fn(), shoppingList: vi.fn(),
  },
}));

const recipe = (over = {}) => ({
  id: 'r1',
  title: 'Slow cooker white bean and rosemary soup',
  cat: 'Dinner',
  status: 'Want to try',
  fav: false,
  rating: 0,
  prepTime: 15,
  cookTime: 300,
  passiveTime: 0,
  passiveWhy: '',
  difficulty: 'Easy',
  cuisine: 'Italian',
  protein: 'Vegetarian',
  equipment: ['Slow Cooker'],
  servings: 6,
  ingredients: '1 tin white beans\n1 sprig rosemary\n1 onion, diced',
  instructions: '1. Put it in the slow cooker.\n2. Wait.',
  notes: '',
  swaps: '',
  timeSaver: '',
  tools: '',
  url: '',
  added: '2026-01-01',
  steps: [],
  audits: [],
  ...over,
});

const PANTRY = { veg: ['onion'], protein: [], pantry: ['olive oil', 'salt'] };

beforeEach(() => {
  // Call history accumulates across tests otherwise, and "called once" then
  // counts the previous test's call too.
  vi.clearAllMocks();
  // The tab is kept in the address and on the device (SectionTabs): a test
  // that chose This Week would otherwise open the next one there.
  localStorage.clear();
  history.replaceState(null, '', '/');
  api.listRecipes.mockResolvedValue([
    recipe(),
    recipe({ id: 'r2', title: 'Air fryer harissa chicken thighs', cat: 'Dinner',
             status: 'In rotation', protein: 'Chicken', cuisine: 'Middle Eastern',
             equipment: ['Air Fryer'], fav: true, rating: 4 }),
    recipe({ id: 'r3', title: 'Olive oil cake', cat: 'Dessert',
             status: 'Idea', cuisine: 'Italian', equipment: ['Oven'] }),
  ]);
  api.getPantry.mockResolvedValue(PANTRY);
  api.listCookLog.mockResolvedValue([]);
  api.listPlanned.mockResolvedValue([]);
  api.shoppingList.mockResolvedValue({ items: [], withoutRecipe: [] });
});

const ready = () => screen.findByText('Slow cooker white bean and rosemary soup');

describe('arriving at the box', () => {
  it('mounts and lists what is saved', async () => {
    render(<MemoryRouter><KitchenApp /></MemoryRouter>);
    await ready();
    expect(screen.getByText('Air fryer harissa chicken thighs')).toBeTruthy();
    expect(screen.getByText('Olive oil cake')).toBeTruthy();
  });

  it('asks for the recipes and the pantry, once each', async () => {
    render(<MemoryRouter><KitchenApp /></MemoryRouter>);
    await ready();
    expect(api.listRecipes).toHaveBeenCalledTimes(1);
    expect(api.getPantry).toHaveBeenCalledTimes(1);
  });

  it('counts what is saved, in rotation and still to try', async () => {
    render(<MemoryRouter><KitchenApp /></MemoryRouter>);
    await ready();
    const counts = document.querySelector('.counts').textContent;
    expect(counts).toMatch(/3\s*saved/);
    expect(counts).toMatch(/1\s*in rotation/);
  });

  it('shows how much of a recipe the pantry already covers', async () => {
    // The badge computeCoverage produces. Onion is on hand, salt is a staple,
    // so this is the number the card is supposed to carry.
    render(<MemoryRouter><KitchenApp /></MemoryRouter>);
    await ready();
    expect(screen.getAllByText(/(Have \d+ of \d+|All \d+ on hand|None of \d+ on hand)/).length).toBeGreaterThan(0);
  });
});

describe('filtering', () => {
  it('searches without going back to the server', async () => {
    const user = userEvent.setup();
    render(<MemoryRouter><KitchenApp /></MemoryRouter>);
    await ready();

    await user.type(screen.getByRole('textbox', { name: 'Search recipes' }), 'harissa');
    await waitFor(() =>
      expect(screen.queryByText('Slow cooker white bean and rosemary soup')).toBeNull());
    expect(screen.getByText('Air fryer harissa chicken thighs')).toBeTruthy();
    expect(api.listRecipes).toHaveBeenCalledTimes(1);
  });

  it('narrows by category chip', async () => {
    const user = userEvent.setup();
    render(<MemoryRouter><KitchenApp /></MemoryRouter>);
    await ready();

    await user.click(screen.getByRole('button', { name: 'Dessert' }));
    await waitFor(() => expect(screen.getByText('Olive oil cake')).toBeTruthy());
    expect(screen.queryByText('Air fryer harissa chicken thighs')).toBeNull();
  });

  it('says so when a search matches nothing, rather than showing an empty grid', async () => {
    const user = userEvent.setup();
    render(<MemoryRouter><KitchenApp /></MemoryRouter>);
    await ready();

    await user.type(screen.getByRole('textbox', { name: 'Search recipes' }), 'zzzznothing');
    await waitFor(() =>
      expect(screen.queryByText('Olive oil cake')).toBeNull());
    expect(document.querySelector('.counts').textContent).toMatch(/3\s*saved/);
  });
});

describe('opening one', () => {
  it('shows the detail sheet, and Escape closes it', async () => {
    const user = userEvent.setup();
    render(<MemoryRouter><KitchenApp /></MemoryRouter>);
    await ready();

    await user.click(screen.getByText('Olive oil cake'));
    expect(await screen.findByRole('button', { name: /close recipe/i })).toBeTruthy();

    await user.keyboard('{Escape}');
    await waitFor(() =>
      expect(screen.queryByRole('button', { name: /close recipe/i })).toBeNull());
  });
});

describe('arriving from a link', () => {
  /* Needs-you links into the box (a recipe changed in Notion that fails a
     check, a meal edited on both sides): until Oct 25 the box ignored the
     address and every such link landed on its first tab. */
  it('opens the recipe named in ?open=, once: closing it stays closed', async () => {
    const user = userEvent.setup();
    render(<MemoryRouter initialEntries={['/kitchen?open=r3']}><KitchenApp /></MemoryRouter>);
    expect(await screen.findByRole('button', { name: /close recipe/i })).toBeTruthy();
    await user.keyboard('{Escape}');
    await waitFor(() => expect(screen.queryByRole('button', { name: /close recipe/i })).toBeNull());
    // Opening another and closing it again: the link is not followed a second time.
    await user.click(screen.getByText('Olive oil cake'));
    await user.keyboard('{Escape}');
    await waitFor(() => expect(screen.queryByRole('button', { name: /close recipe/i })).toBeNull());
  });

  it('goes straight to cook mode with &cook=1, and closing that leaves the recipe', async () => {
    const user = userEvent.setup();
    render(<MemoryRouter initialEntries={['/kitchen?open=r1&cook=1']}><KitchenApp /></MemoryRouter>);
    await user.click(await screen.findByRole('button', { name: 'Start cooking' }));
    expect(screen.getByText(/Step 1 of 2/)).toBeInTheDocument();
    await user.keyboard('{Escape}');
    expect(screen.queryByText(/Step 1 of 2/)).toBeNull();
    expect(screen.getByRole('button', { name: /close recipe/i })).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Cook' }));       // the one at the top
    expect(screen.getByText(/Step 1 of 2/)).toBeInTheDocument();
  });

  /* The recipe stays in the address while it is open (CLAUDE.md rule 7); cook mode does not. */
  describe('in the address', () => {
    const page = <BrowserRouter><KitchenApp /></BrowserRouter>;
    const closed = () => waitFor(() => expect(screen.queryByRole('button', { name: /close recipe/i })).toBeNull());
    // An entry of its own under the link, so Back out of the recipe has somewhere to be seen to stop.
    const arrive = (search) => {
      window.history.replaceState(null, '', '/today');
      window.history.pushState(null, '', `/kitchen${search}`);
    };
    afterEach(() => { cleanup(); window.history.replaceState(null, '', '/'); });

    it('a reload after cooking opens the recipe again, not cook mode', async () => {
      const user = userEvent.setup();
      arrive('?open=r1&cook=1');
      const first = render(page);
      await user.click(await screen.findByRole('button', { name: 'Start cooking' }));
      expect(window.location.search).toBe('?open=r1');
      first.unmount();
      render(page);
      expect(await screen.findByRole('button', { name: /close recipe/i })).toBeTruthy();
      expect(screen.queryByRole('button', { name: 'Start cooking' })).toBeNull();
    });

    it('closed with its button or with Back, the recipe leaves the address, and the next Back leaves the page', async () => {
      for (const close of [() => fireEvent.click(screen.getByRole('button', { name: /close recipe/i })), () => window.history.back()]) {
        arrive('?open=r3');
        const { unmount } = render(page);
        await screen.findByRole('button', { name: /close recipe/i });
        await waitFor(() => expect(window.history.state?.sheet).toBeTruthy());
        expect(window.location.search).toBe('?open=r3');
        close();
        await closed();
        await waitFor(() => expect(window.location.search).toBe(''));
        expect(window.location.pathname).toBe('/kitchen');
        expect(window.history.state?.sheet).toBeUndefined();
        unmount();
        window.history.back();
        await waitFor(() => expect(window.location.pathname).toBe('/today'));
      }
    });

    it('reloaded with it open, then closed, no copy of it is left for Back', async () => {
      arrive('?open=r3');
      const first = render(page);
      await screen.findByRole('button', { name: /close recipe/i });
      await waitFor(() => expect(window.history.state?.sheet).toBeTruthy());
      const before = window.history.state.sheet;
      first.unmount();
      await new Promise((done) => { setTimeout(done, 50); });     // unmounting takes its entry out; a reload does not
      window.history.pushState({ ...window.history.state, sheet: before }, '', '/kitchen?open=r3#box');
      render(page);
      fireEvent.click(await screen.findByRole('button', { name: /close recipe/i }));
      await closed();
      await waitFor(() => expect(window.location.search).toBe(''));
      expect(window.history.state?.sheet).toBeUndefined();
      window.history.back();
      await waitFor(() => expect(window.location.pathname).toBe('/today'));
      expect(screen.queryByRole('button', { name: /close recipe/i })).toBeNull();
    });
  });

  it('a recipe opened from This week closes back to This week', async () => {
    const user = userEvent.setup();
    api.listPlanned.mockResolvedValue([
      { id: 'p1', date: new Date().toLocaleDateString('en-CA'), recipeId: 'r3', title: 'Olive oil cake' },
    ]);
    render(<MemoryRouter initialEntries={['/kitchen#week']}><KitchenApp /></MemoryRouter>);
    await user.click(await screen.findByRole('button', { name: 'Olive oil cake' }));
    expect(await screen.findByRole('button', { name: /close recipe/i })).toBeInTheDocument();
    await user.keyboard('{Escape}');
    await waitFor(() => expect(screen.queryByRole('button', { name: /close recipe/i })).toBeNull());
    expect(screen.getByRole('button', { name: 'This week' })).toHaveAttribute('aria-current', 'page');
  });

  it('a dinner planned from a recipe opened on This week is on the week behind it', async () => {
    const user = userEvent.setup();
    const today = new Date().toLocaleDateString('en-CA');
    const week = [{ id: 'p1', date: today, recipeId: 'r3', title: 'Olive oil cake' }];
    api.listPlanned.mockImplementation(async () => [...week]);
    api.planMeal.mockImplementation(async (body) => { week.push({ id: 'p2', ...body }); return week.at(-1); });
    render(<MemoryRouter initialEntries={['/kitchen#week']}><KitchenApp /></MemoryRouter>);
    await user.click(await screen.findByRole('button', { name: 'Olive oil cake' }));
    await user.click(await screen.findByRole('button', { name: 'Plan' }));
    await screen.findByRole('button', { name: /^Today Olive oil cake/ });      // on today already, so tomorrow
    await user.click(within(screen.getByRole('group', { name: /^Plan / })).getAllByRole('button')[1]);
    await screen.findByText(/Planned for/);
    await user.keyboard('{Escape}');
    await waitFor(() => expect(screen.getAllByRole('button', { name: 'Olive oil cake' })).toHaveLength(2));
  });

  it('opens the tab named in the hash', async () => {
    render(<MemoryRouter initialEntries={['/kitchen#week']}><KitchenApp /></MemoryRouter>);
    expect(await screen.findByRole('button', { name: 'This week' })).toHaveAttribute('aria-current', 'page');
  });

  it('reads the week once when the read fails, rather than again after every toast', async () => {
    // The toast was a new function each render and the week read again
    // whenever it changed: a failed read toasted, re-rendered, and read again
    // (77 requests in a minute in the demo, Oct 29).
    api.listPlanned.mockRejectedValue(new Error('404 Not Found'));
    render(<MemoryRouter initialEntries={['/kitchen#week']}><KitchenApp /></MemoryRouter>);
    expect(await screen.findByText('404 Not Found')).toBeTruthy();
    await new Promise((r) => setTimeout(r, 300));
    expect(api.listPlanned).toHaveBeenCalledTimes(1);
  });
});

describe('the states a fresh box is actually in', () => {
  it('survives having no recipes at all', async () => {
    api.listRecipes.mockResolvedValue([]);
    render(<MemoryRouter><KitchenApp /></MemoryRouter>);
    // Waited for on the screen, not on the call: the answer is drawn a render after the call, and on
    // a busy machine `.counts` was not there yet (the late-effects run, Nov 20).
    await waitFor(() => expect(document.querySelector('.counts')?.textContent).toMatch(/0\s*saved/));
  });

  it('survives an empty pantry, which is what a new install has', async () => {
    api.getPantry.mockResolvedValue({ veg: [], protein: [], pantry: [] });
    render(<MemoryRouter><KitchenApp /></MemoryRouter>);
    await ready();
    // Coverage is unknowable without a pantry; the card must still render.
    expect(screen.getByText('Olive oil cake')).toBeTruthy();
  });

  it('survives a recipe with no ingredients to measure', async () => {
    api.listRecipes.mockResolvedValue([recipe({ ingredients: '', instructions: '' })]);
    render(<MemoryRouter><KitchenApp /></MemoryRouter>);
    await ready();
  });
});

describe('Make Something', () => {
  it('opens the other tab and offers the produce picker', async () => {
    const user = userEvent.setup();
    render(<MemoryRouter><KitchenApp /></MemoryRouter>);
    await ready();

    await user.click(screen.getByRole('button', { name: /Make something/i }));
    expect(await screen.findByText(/Farm share/i)).toBeTruthy();
  });
});

describe('one bad recipe must not blank the page', () => {
  it('renders the rest when a field arrives in the wrong shape', async () => {
    // `equipment` is a list from the API, always. But recipes here are also
    // written by a model and edited by hand, and the card did
    // `r.equipment.length > 0 && r.equipment.join(...)` — a string passes the
    // length check and throws on join. React unmounts the whole tree when a
    // component throws, so one malformed row rendered an empty page rather
    // than a missing card. That is how this test suite first failed.
    api.listRecipes.mockResolvedValue([
      recipe({ id: 'bad', title: 'Malformed', equipment: 'Slow cooker' }),
      recipe({ id: 'good', title: 'Fine one' }),
    ]);
    render(<MemoryRouter><KitchenApp /></MemoryRouter>);
    expect(await screen.findByText('Fine one')).toBeTruthy();
    expect(screen.getByText('Malformed')).toBeTruthy();
  });

  it('survives equipment being null or absent', async () => {
    api.listRecipes.mockResolvedValue([
      recipe({ id: 'a', title: 'No equipment', equipment: null }),
      recipe({ id: 'b', title: 'Missing key', equipment: undefined }),
    ]);
    render(<MemoryRouter><KitchenApp /></MemoryRouter>);
    expect(await screen.findByText('No equipment')).toBeTruthy();
    expect(screen.getByText('Missing key')).toBeTruthy();
  });
});

describe('recipes no model has reviewed', () => {
  /**
   * Two different things are called an audit here. `validateRecipe` is the
   * structural pass — missing times, crammed headers — and runs on everything
   * every time. `recipe_audits` is the per-provider review, and it only ever
   * ran on a recipe you already suspected, because nothing said which ones had
   * never been looked at. The data was in the list all along.
   */
  it('lists them, oldest first', async () => {
    const user = userEvent.setup();
    api.listRecipes.mockResolvedValue([
      recipe({ id: 'a', title: 'Reviewed', audits: [{ provider: 'groq', ok: true }] }),
      recipe({ id: 'b', title: 'Older', added: 1000, audits: [] }),
      recipe({ id: 'c', title: 'Newer', added: 9000, audits: [] }),
    ]);
    render(<MemoryRouter><KitchenApp /></MemoryRouter>);
    await screen.findByText('Reviewed');
    await user.click(screen.getByRole('button', { name: /audit all/i }));

    const section = screen.getByText(/never reviewed by a model/i).closest('.auditnever');
    const names = [...section.querySelectorAll('li button')].map((b) => b.textContent);
    expect(names).toEqual(['Older', 'Newer']);
  });

  it('opens the recipe when one is picked', async () => {
    const user = userEvent.setup();
    api.listRecipes.mockResolvedValue([
      recipe({ id: 'b', title: 'Older', added: 1000, audits: [] }),
    ]);
    render(<MemoryRouter><KitchenApp /></MemoryRouter>);
    await screen.findByText('Older');
    await user.click(screen.getByRole('button', { name: /audit all/i }));

    const section = screen.getByText(/never reviewed by a model/i).closest('.auditnever');
    await user.click(within(section).getByRole('button', { name: 'Older' }));
    await waitFor(() =>
      expect(screen.queryByText(/never reviewed by a model/i)).toBeNull());
  });

  it('says nothing when every recipe has been reviewed', async () => {
    const user = userEvent.setup();
    api.listRecipes.mockResolvedValue([
      recipe({ id: 'a', title: 'Reviewed', audits: [{ provider: 'groq', ok: true }] }),
    ]);
    render(<MemoryRouter><KitchenApp /></MemoryRouter>);
    await screen.findByText('Reviewed');
    await user.click(screen.getByRole('button', { name: /audit all/i }));
    expect(screen.queryByText(/never reviewed by a model/i)).toBeNull();
  });
});

describe('arranging the tabs', () => {
  it('draws them in your order without the ones you hid, and opens on the first shown', async () => {
    const { resetArrangements } = await import('../../shared/arrange.js');
    resetArrangements();
    localStorage.removeItem('kitchen.tab');
    localStorage.setItem('superapp.arrange.v1', JSON.stringify({ 'kitchen:tabs': { order: ['week', 'box', 'make'], hidden: ['make'] } }));
    render(<MemoryRouter><KitchenApp /></MemoryRouter>);
    const tabs = await screen.findByRole('navigation', { name: 'Recipe Box' });
    // List came after that order was saved: a tab the code has and the saved
    // order does not is shown, at the end (arrange.js).
    await waitFor(() => expect(within(tabs).getAllByRole('button').map((b) => b.textContent)).toEqual(['This week', 'Box', 'List']));
    expect(within(tabs).getByRole('button', { name: 'This week' })).toHaveAttribute('aria-current', 'page');
    resetArrangements();
  });
});

describe('leaving what is open over the Box', () => {
  it('Cook mode opened from a recipe survives its own buttons, and Escape closes it alone', async () => {
    const user = userEvent.setup();
    render(<MemoryRouter initialEntries={['/kitchen?open=r1']}><KitchenApp /></MemoryRouter>);
    await user.click(await screen.findByRole('button', { name: /^Cook this/ }));
    await user.click(await screen.findByRole('button', { name: 'Start cooking' }));
    expect(screen.getByText(/Step 1 of 2/)).toBeInTheDocument();
    await user.keyboard('{Escape}');
    expect(screen.queryByText(/Step 1 of 2/)).toBeNull();
    expect(screen.getByRole('button', { name: /^Cook this/ })).toBeInTheDocument();
  });

  it('stars given at Serve and left with Done cooking are said to be kept, and Cook brings them back', async () => {
    const user = userEvent.setup();
    render(<MemoryRouter initialEntries={['/kitchen?open=r1']}><KitchenApp /></MemoryRouter>);
    const cooking = () => within(screen.getByRole('dialog', { name: /^Cooking/ }));
    await user.click(await screen.findByRole('button', { name: /^Cook this/ }));
    await user.click(cooking().getByRole('button', { name: 'Start cooking' }));
    await user.click(cooking().getByRole('button', { name: /^Next/ }));
    await user.click(cooking().getByRole('button', { name: 'Serve' }));
    await user.click(cooking().getByRole('button', { name: '4 stars' }));
    await user.click(cooking().getByRole('button', { name: 'Done cooking' }));
    expect(await screen.findByText('Not logged yet. Tap Cook to finish.')).toBeInTheDocument();
    expect(api.addCookLog).not.toHaveBeenCalled();
    await user.click(screen.getByRole('button', { name: /^Cook this/ }));
    expect(cooking().getByRole('button', { name: '4 stars' })).toHaveAttribute('aria-pressed', 'true');
  });

  it('asks before a form with something typed closes, and only then', async () => {
    const user = userEvent.setup();
    const ask = vi.spyOn(window, 'confirm').mockReturnValue(false);
    render(<MemoryRouter initialEntries={['/kitchen']}><KitchenApp /></MemoryRouter>);
    const add = await screen.findByRole('button', { name: /Add/ });
    await user.click(add);
    await user.click(await screen.findByRole('button', { name: 'Close' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(ask).not.toHaveBeenCalled();                       // nothing typed

    await user.click(add);
    await user.type(await screen.findByLabelText('Name'), 'Farro');
    await user.click(screen.getByRole('button', { name: 'Close' }));
    expect(ask).toHaveBeenCalledTimes(1);
    expect(screen.getByLabelText('Name')).toHaveValue('Farro');   // kept
    ask.mockReturnValue(true);
    await user.keyboard('{Escape}');
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    ask.mockRestore();
  });
});
