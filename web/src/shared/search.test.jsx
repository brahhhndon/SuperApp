/**
 * The search screen.
 *
 * Two of these are about races rather than rendering, because typing a word
 * fires several searches and they can come back in any order. A screen that
 * shows whichever landed last is a screen that intermittently shows results
 * for "chick" under the word "chicken".
 */

import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router';

import Search, { DEBOUNCE_MS, readTerms, rememberTerm } from './Search.jsx';
import { searchEverything } from './api.js';

vi.mock('./api.js', () => ({ searchEverything: vi.fn(), capture: { get: vi.fn(async () => ({ items: [] })), post: vi.fn() } }));

const answer = (over = {}) => ({
  query: 'x',
  total: 0,
  errors: {},
  results: { dining: [], kitchen: [], city: [], career: [] },
  ...over,
});

const hit = (section, title, subtitle = '', kind = '') => ({ section, title, subtitle, kind });

const paint = () => render(<MemoryRouter><Search /></MemoryRouter>);
const box = () => screen.getByRole('searchbox');

beforeEach(() => {
  vi.clearAllMocks();
  searchEverything.mockResolvedValue(answer());
});

describe('asking', () => {
  it('does not search until the typing pauses', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
      paint();
      await user.type(box(), 'chicken');

      // Seven keystrokes, no pause: nothing has been asked yet.
      expect(searchEverything).not.toHaveBeenCalled();
      await vi.advanceTimersByTimeAsync(DEBOUNCE_MS + 50);
      await waitFor(() => expect(searchEverything).toHaveBeenCalledTimes(1));
      expect(searchEverything).toHaveBeenCalledWith('chicken');
    } finally {
      vi.useRealTimers();
    }
  });

  it('asks nothing at all for an empty box', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      paint();
      await vi.advanceTimersByTimeAsync(DEBOUNCE_MS + 50);
      expect(searchEverything).not.toHaveBeenCalled();
    } finally {
      vi.useRealTimers();
    }
  });

  it('an earlier answer cannot overwrite a later one', async () => {
    /* Typing fires several searches and they can come back in any order. The
       one that matters is the one for what is currently in the box. */
    let releaseFirst;
    searchEverything
      .mockImplementationOnce(() => new Promise((resolve) => {
        releaseFirst = () => resolve(answer({ query: 'chick', total: 1, results: {
          dining: [hit('dining', 'Stale Result')], kitchen: [], city: [], career: [] } }));
      }))
      .mockResolvedValue(answer({ query: 'chicken', total: 1, results: {
        dining: [], kitchen: [hit('kitchen', 'Fresh Result')], city: [], career: [] } }));

    const user = userEvent.setup();
    paint();
    await user.type(box(), 'chick');
    await waitFor(() => expect(searchEverything).toHaveBeenCalledTimes(1));
    await user.type(box(), 'en');
    await screen.findByText('Fresh Result');

    // The slow first search lands now, for a term nobody is looking at.
    releaseFirst();
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.queryByText('Stale Result')).toBeNull();
    expect(screen.getByText('Fresh Result')).toBeInTheDocument();
  });
});

describe('showing', () => {
  it('groups hits under the section they came from', async () => {
    searchEverything.mockResolvedValue(answer({
      query: 'italian', total: 2,
      results: {
        dining: [hit('dining', 'Quarter Sessions', 'Park Slope · Sardinian', 'restaurant')],
        kitchen: [hit('kitchen', 'Braised fennel', 'Dinner · Italian', 'recipe')],
        city: [], career: [],
      },
    }));
    const user = userEvent.setup();
    paint();
    await user.type(box(), 'italian');

    const dining = (await screen.findByText('Date Night')).closest('section');
    expect(within(dining).getByText('Quarter Sessions')).toBeInTheDocument();
    expect(within(dining).getByText(/Park Slope/)).toBeInTheDocument();

    const kitchen = screen.getByText('Recipe Box').closest('section');
    expect(within(kitchen).getByText('Braised fennel')).toBeInTheDocument();
  });

  it('says how many it found', async () => {
    searchEverything.mockResolvedValue(answer({ query: 'x', total: 1, results: {
      dining: [hit('dining', 'One Thing')], kitchen: [], city: [], career: [] } }));
    const user = userEvent.setup();
    paint();
    await user.type(box(), 'x');
    expect(await screen.findByText(/1 result for/)).toBeInTheDocument();
  });

  it('says plainly when there is nothing, rather than showing an empty page', async () => {
    searchEverything.mockResolvedValue(answer({ query: 'zzz', total: 0 }));
    const user = userEvent.setup();
    paint();
    await user.type(box(), 'zzz');
    expect(await screen.findByText(/Nothing matching/)).toBeInTheDocument();
  });

  it('names a section that could not be searched', async () => {
    /* "No results" is an answer people believe. A broken recipe box must not
       be able to look like an empty one. */
    searchEverything.mockResolvedValue(answer({
      query: 'x', total: 0, errors: { city: 'saved db is gone' },
    }));
    const user = userEvent.setup();
    paint();
    await user.type(box(), 'x');
    const complaint = await screen.findByText(/could not be searched/);
    expect(complaint.textContent).toContain('NYC Today');
    expect(complaint.textContent).toContain('saved db is gone');
    // And no match is claimed only of the rest.
    expect(screen.getByText('Nothing matching “x” in the sections that could be searched.')).toBeInTheDocument();
  });

  it('claims no missing match when no section could be searched', async () => {
    searchEverything.mockResolvedValue(answer({
      query: 'x', total: 0, errors: { dining: 'a', kitchen: 'b', city: 'c', career: 'd' },
    }));
    const user = userEvent.setup();
    paint();
    await user.type(box(), 'x');
    expect(await screen.findByText('The search didn’t work in any section.')).toBeInTheDocument();
    expect(screen.queryByText(/Nothing matching/)).toBeNull();
  });

  it('marks a hit found by meaning, after the word matches', async () => {
    searchEverything.mockResolvedValue(answer({
      query: 'taco place in roma', total: 2,
      results: { dining: [], kitchen: [], city: [], career: [], trip: [
        hit('trip', 'Taqueria Orinoco', 'Restaurants · Roma Norte', 'place'),
        { ...hit('trip', 'El Califa', 'Restaurants · Condesa', 'place'), how: 'meaning', score: 0.71 },
      ] },
    }));
    const user = userEvent.setup();
    paint();
    await user.type(box(), 'taco place in roma');
    const similar = await screen.findByText('El Califa');
    const row = similar.closest('li');
    expect(row).toHaveClass('is-meaning');
    expect(within(row).getByText('AI · similar')).toBeInTheDocument();
    expect(screen.getByText('Taqueria Orinoco').closest('li')).not.toHaveClass('is-meaning');
  });

  it('says when only the words were searched', async () => {
    searchEverything.mockResolvedValue(answer({
      query: 'tacos', total: 0, meaning: { ok: false, note: 'GEMINI_API_KEY is not set' },
    }));
    const user = userEvent.setup();
    paint();
    await user.type(box(), 'tacos');
    expect(await screen.findByText(/Words only: GEMINI_API_KEY is not set/)).toBeInTheDocument();
  });

  it('a result opens where the server says, a recipe itself', async () => {
    searchEverything.mockResolvedValue(answer({
      query: 'salmon', total: 1,
      results: { dining: [], kitchen: [{ ...hit('kitchen', 'Salmon bowls', 'Dinner', 'recipe'), href: '/kitchen?open=r1' }],
        city: [], career: [] },
    }));
    const user = userEvent.setup();
    paint();
    await user.type(box(), 'salmon');
    expect(await screen.findByRole('link', { name: 'Salmon bowls' })).toHaveAttribute('href', '/kitchen?open=r1');
  });

  it('reports a failed search instead of looking empty', async () => {
    searchEverything.mockRejectedValue(new Error('the server said no'));
    const user = userEvent.setup();
    paint();
    await user.type(box(), 'x');
    expect(await screen.findByText('the server said no')).toBeInTheDocument();
  });
});

describe('empty: recents (DESIGN.md §6, "recents when empty")', () => {
  beforeEach(() => { localStorage.clear(); });

  it('shows nothing extra when there is nothing recent', () => {
    paint();
    expect(screen.queryByText('Recent searches')).toBeNull();
    expect(screen.queryByText('Recently opened')).toBeNull();
  });

  it('remembers a search whose result was opened, and offers it again', async () => {
    searchEverything.mockResolvedValue(answer({ query: 'fennel', total: 1, results: {
      dining: [], kitchen: [{ ...hit('kitchen', 'Braised fennel'), href: '/kitchen?open=1' }], city: [], career: [] } }));
    const user = userEvent.setup();
    const first = paint();
    await user.type(box(), 'fennel');
    await user.click(await screen.findByRole('link', { name: 'Braised fennel' }));
    expect(readTerms()).toEqual(['fennel']);
    first.unmount();

    paint();
    const recent = screen.getByRole('region', { name: 'Recent searches' });
    await user.click(within(recent).getByRole('button', { name: 'fennel' }));
    expect(box()).toHaveValue('fennel');
  });

  it('keeps five, newest first, without repeats', () => {
    ['a', 'b', 'c', 'd', 'e', 'f', 'B'].forEach((t) => rememberTerm(t));
    expect(readTerms()).toEqual(['B', 'f', 'e', 'd', 'c']);
  });

  it("lists the palette's recent screens as places to go back to", () => {
    localStorage.setItem('palette.recent', JSON.stringify(['go-today', 'do-theme', 'go-kitchen']));
    paint();
    const opened = screen.getByRole('region', { name: 'Recently opened' });
    // Only the ones that go somewhere: "Switch theme" is a verb, not a place.
    expect(within(opened).getAllByRole('link').map((a) => a.textContent)).toEqual(['Today', 'Recipe Box']);
  });
});

describe('closing', () => {
  const Where = () => <p data-testid="where">{useLocation().pathname}</p>;
  const from = (path) => render(
    <MemoryRouter initialEntries={[path, '/search']} initialIndex={1}>
      <Routes>
        <Route path="/search" element={<><Where /><Search /></>} />
        <Route path="*" element={<Where />} />
      </Routes>
    </MemoryRouter>,
  );

  it('has a visible Close that goes back to the page it was opened from', async () => {
    from('/money');
    await userEvent.click(screen.getByRole('button', { name: 'Close' }));
    expect(screen.getByTestId('where')).toHaveTextContent('/money');
  });

  it('goes to Today when Search was the first page of the visit', async () => {
    render(
      <MemoryRouter initialEntries={['/search']}>
        <Routes>
          <Route path="/search" element={<Search />} />
          <Route path="/today" element={<Where />} />
        </Routes>
      </MemoryRouter>,
    );
    await userEvent.click(screen.getByRole('button', { name: 'Close' }));
    expect(screen.getByTestId('where')).toHaveTextContent('/today');
  });

  it('Escape closes it, but not from a field, where a note being typed stays', async () => {
    from('/money');
    await userEvent.click(box());
    await userEvent.keyboard('{Escape}');
    expect(screen.getByTestId('where')).toHaveTextContent('/search');
    await userEvent.click(document.body);
    await userEvent.keyboard('{Escape}');
    expect(screen.getByTestId('where')).toHaveTextContent('/money');
  });
});
