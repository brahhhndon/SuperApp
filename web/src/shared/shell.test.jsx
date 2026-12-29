/**
 * The shell: routing, and the one thing it does that is not navigation —
 * stamping `data-section` on the document element, which is what every palette
 * in tokens.css hangs off.
 */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import App from '../App.jsx';
import { SECTIONS, sectionForPath } from './sections.js';

// dining and kitchen fetch on mount. These tests are about the shell — routing,
// theming, navigation — not about what a section does with its data, so the
// network is stubbed to an empty success rather than mocked per endpoint.
beforeEach(() => {
  globalThis.fetch = vi.fn().mockResolvedValue({
    ok: true,
    status: 200,
    statusText: 'OK',
    json: () => Promise.resolve([]),
  });
});

// Every section is a lazy chunk, so the first assertion after a route change
// waits on a dynamic import — transform included, the first time. Under the
// full suite (eighteen files, each with its own jsdom) that regularly runs past
// testing-library's default second, and "routes to city" failed roughly one run
// in three while passing every time it was run alone.
//
// The timeout is not the behavior under test. What is under test is that the
// route eventually renders that section; how long the machine takes to compile
// a chunk is not a property of the shell. So these waits get room, and a real
// routing break still fails — just five seconds later.
const CHUNK_LOAD = { timeout: 5000 };

function renderAt(path) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  );
}

afterEach(() => {
  document.documentElement.removeAttribute('data-section');
});

describe('routing', () => {
  // Assertions are on what the *shell* controls — which section is active — not
  // on section content. The sections are lazy chunks that render their own real
  // apps now, so their markup is their business and would make these tests
  // fail every time a heading was reworded.
  const activeTab = (container) => container.querySelector('.shell-tab.is-active');

  it('sends the bare root to Unified Today', () => {
    const { container } = renderAt('/');
    expect(activeTab(container)).toHaveClass('shell-tab-today');
  });

  it('sends an old /home link or bookmark to Today', () => {
    const { container } = renderAt('/home');
    expect(activeTab(container)).toHaveClass('shell-tab-today');
  });

  it('routes each section to its own path', () => {
    for (const section of SECTIONS) {
      const { container, unmount } = renderAt(section.path);
      expect(activeTab(container)).toHaveAttribute('data-for', section.id);
      unmount();
    }
  });

  it('keeps a section active for its sub-paths', () => {
    // dining's admin deep links have to stay inside the section rather than 404.
    const { container } = renderAt('/dining/admin/discovery/42');
    expect(activeTab(container)).toHaveAttribute('data-for', 'dining');
  });

  it('sends an unknown path to the default section', () => {
    const { container } = renderAt('/nonsense');
    expect(activeTab(container)).toHaveAttribute('data-for', 'dining');
  });

  it('routes to city', async () => {
    // Every section is real now — `SectionPending` has no section left to
    // render and is kept only for the next one to be added.
    const { container } = renderAt('/city');
    await waitFor(() => expect(container.querySelector('.city-root')).toBeInTheDocument(), CHUNK_LOAD);
  });
});

describe('lazy sections', () => {
  it('dining actually loads and renders its own app', async () => {
    // The point of the move: this is dining's real component tree, in the
    // merged app, not a placeholder.
    const { container } = renderAt('/dining');
    await waitFor(() => expect(container.querySelector('.dn-root')).toBeInTheDocument(), CHUNK_LOAD);
  });

  it('city actually loads and renders its own app', async () => {
    // The last of the three. This is the React port of what was 2,733 lines of
    // hand-written HTML, and the sentence-shaped controls are the tell.
    renderAt('/city');
    await waitFor(() => expect(screen.getByRole('button', { name: 'Tomorrow' })).toBeInTheDocument(), CHUNK_LOAD);
  });

  it('kitchen actually loads and renders its own app', async () => {
    renderAt('/kitchen');
    await waitFor(() => expect(screen.getByRole('navigation', { name: 'Recipe Box' })).toBeInTheDocument(), CHUNK_LOAD);
  });

  it('each section ships as its own chunk', async () => {
    // Lazily imported, so opening Date Night does not download the recipe box —
    // and a section that fails to load fails alone.
    const dining = await import('../sections/dining/index.jsx');
    const kitchen = await import('../sections/kitchen/index.jsx');
    expect(dining.default).not.toBe(kitchen.default);
  });
});

describe('section theming', () => {
  it('stamps the section on the document element, not a wrapper', () => {
    // html and body both paint the ground; a wrapper would leave the page
    // behind them the wrong color when content is short or iOS rubber-bands.
    renderAt('/kitchen');
    expect(document.documentElement).toHaveAttribute('data-section', 'kitchen');
  });

  it('re-stamps when the section changes', async () => {
    renderAt('/dining');
    expect(document.documentElement).toHaveAttribute('data-section', 'dining');

    await userEvent.click(screen.getByRole('link', { name: /Recipe Box/ }));
    expect(document.documentElement).toHaveAttribute('data-section', 'kitchen');
  });

  it('names the section in the document title', () => {
    renderAt('/city');
    expect(document.title).toBe('NYC Today · Super App');
  });

  it('names a page that is not a section too', () => {
    renderAt('/schedules');
    expect(document.title).toBe('Schedules · Super App');
  });
});

describe('navigation', () => {
  it('offers every section', () => {
    renderAt('/dining');
    const nav = screen.getByRole('navigation', { name: 'Sections' });
    for (const section of SECTIONS) {
      expect(within(nav).getByRole('link', { name: new RegExp(section.name) })).toBeInTheDocument();
    }
  });

  it('provides a 5-slot bottom tab bar on phone with Today, Money, Date Night, Recipes and More', () => {
    const { container } = renderAt('/kitchen');
    const dock = container.querySelector('nav.shell-dock[aria-label="Primary"]');
    expect(dock).not.toBeNull();
    expect(container.querySelector('a.shell-home')).toBeNull();
    expect(container.querySelector('nav.shell-reach')).toBeNull();
    const labels = [...dock.querySelectorAll('.shell-dock-label')].map((n) => n.textContent);
    expect(labels).toEqual(['Today', 'Money', 'Date Night', 'Recipes', 'More']);
    expect(dock.querySelector('.shell-dock-item.is-active')).toHaveAttribute('data-for', 'kitchen');
  });

  it('marks More active when visiting a non-pinned section', () => {
    const { container } = renderAt('/trip');
    const dock = container.querySelector('nav.shell-dock[aria-label="Primary"]');
    expect(dock.querySelector('.shell-dock-more')).toHaveClass('is-active');
  });

  it('names where you are for the phone’s top bar', () => {
    const { container } = renderAt('/kitchen');
    expect(container.querySelector('.shell-brand-name')).toHaveTextContent('Recipe Box');
    // No subtitle under it ("Cooking", "All three"): dropped as noise, 2026-11-06.
    expect(container.querySelector('.shell-brand-eyebrow')).toBeNull();
    expect(container.querySelector('.shell-tab-eyebrow')).toBeNull();
  });

  it('marks exactly one tab active', () => {
    const { container } = renderAt('/kitchen');
    const active = container.querySelectorAll('.shell-tab.is-active');
    expect(active).toHaveLength(1);
    expect(active[0]).toHaveAttribute('data-for', 'kitchen');
  });

  it('moves between sections on click', async () => {
    const { container } = renderAt('/dining');
    await userEvent.click(screen.getByRole('link', { name: /NYC Today/ }));
    await waitFor(() => expect(container.querySelector('.city-root')).toBeInTheDocument(), CHUNK_LOAD);
    expect(document.documentElement.dataset.section).toBe('city');
  });

  it('has a skip link ahead of the nav', () => {
    // Three tabs of chrome before the content on every page is exactly the
    // situation a skip link exists for.
    const { container } = renderAt('/dining');
    const first = container.querySelector('.shell a, .shell button');
    expect(first).toHaveClass('shell-skip');
    expect(first).toHaveAttribute('href', '#main');
  });

  it('points the skip link at a real target', () => {
    const { container } = renderAt('/dining');
    expect(container.querySelector('#main')).toBeInTheDocument();
  });
});

describe('sectionForPath', () => {
  it('matches a section root and its children', () => {
    expect(sectionForPath('/dining').id).toBe('dining');
    expect(sectionForPath('/dining/admin').id).toBe('dining');
  });

  it('does not match a path that merely starts with the same letters', () => {
    // `/diningroom` is not `/dining`. A bare `startsWith` would say it is.
    expect(sectionForPath('/diningroom')).toBeNull();
  });

  it('returns null for an unknown path', () => {
    expect(sectionForPath('/')).toBeNull();
    expect(sectionForPath('/nonsense')).toBeNull();
  });
});

describe('the nav publishes its height', () => {
  it('sets --shell-bar-h so a section can stick below it', async () => {
    // Discoveries' filter bar is also sticky. Without a real number to sit
    // below it pinned to top: 0 with a higher z-index and covered these tabs
    // entirely as soon as you scrolled — you could not change section without
    // scrolling back to the top.
    renderAt('/dining');
    await waitFor(() => {
      const value = document.documentElement.style.getPropertyValue('--shell-bar-h');
      expect(value).toMatch(/^\d+px$/);
    });
  });

  it('survives an environment with no ResizeObserver', () => {
    // jsdom has none by default, and neither do some older mobile browsers.
    // The first measurement still has to land, or the fallback in the CSS is
    // the only thing holding the layout up.
    const original = globalThis.ResizeObserver;
    delete globalThis.ResizeObserver;
    try {
      expect(() => renderAt('/dining')).not.toThrow();
    } finally {
      if (original) globalThis.ResizeObserver = original;
    }
  });
});

describe('the current tab stays on screen', () => {
  /* jsdom does no layout, so the geometry is supplied: a nav 300px wide and,
     for the case that matters, a Trip tab sitting at 500px — off its right
     edge, which is where it was on an 800px window with six tabs. */
  function place(navBox, tabBox) {
    const original = Element.prototype.getBoundingClientRect;
    vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(function box() {
      if (this.classList?.contains('shell-nav')) return { left: navBox[0], right: navBox[1], width: navBox[1] - navBox[0], height: 56, top: 0, bottom: 56 };
      if (this.classList?.contains('is-active')) return { left: tabBox[0], right: tabBox[1], width: tabBox[1] - tabBox[0], height: 40, top: 0, bottom: 40 };
      return original.call(this);
    });
  }

  afterEach(() => vi.restoreAllMocks());

  it('scrolls the nav to a tab that is off its edge', () => {
    place([0, 300], [500, 580]);
    renderAt('/trip');
    const nav = screen.getByRole('navigation', { name: 'Sections' });
    // Centered: 500 − 0 − (300 − 80) / 2 = 390.
    expect(nav.scrollLeft).toBe(390);
  });

  it('leaves the nav alone when the tab is already visible', () => {
    place([0, 300], [100, 180]);
    renderAt('/dining');
    expect(screen.getByRole('navigation', { name: 'Sections' }).scrollLeft).toBe(0);
  });

  it('decides from the last layout, not from where the fallback font left it', async () => {
    /* The tab's place in the row, moved by the nav's scroll as a browser
       would. On the fallback font Career sat at 500, off the edge; once Geist
       swapped in it sat at 200, inside it. The nav must end where a load with
       Geist already there leaves it: at the start, not still centered. */
    let at = 500;
    const original = Element.prototype.getBoundingClientRect;
    vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(function box() {
      if (this.classList?.contains('shell-nav')) return { left: 0, right: 300, width: 300, height: 56, top: 0, bottom: 56 };
      if (this.classList?.contains('is-active')) {
        const left = at - this.closest('.shell-nav').scrollLeft;
        return { left, right: left + 80, width: 80, height: 40, top: 0, bottom: 40 };
      }
      return original.call(this);
    });
    let swapped;
    const ready = new Promise((resolve) => { swapped = resolve; });
    Object.defineProperty(document, 'fonts', { configurable: true, value: { ready } });
    try {
      renderAt('/career');
      const nav = screen.getByRole('navigation', { name: 'Sections' });
      expect(nav.scrollLeft).toBe(390);
      at = 200;
      swapped();
      await waitFor(() => expect(nav.scrollLeft).toBe(0));
    } finally {
      delete document.fonts;
    }
  });
});

describe('In-place Add and Search triggers', () => {
  it('opens Quick Capture and Command Palette in place from the top bar without a floating pill', async () => {
    const view = renderAt('/today');
    await waitFor(() => expect(view.container.querySelector('.shell-main')).not.toBeNull(), CHUNK_LOAD);
    expect(view.container.querySelector('.shell-reach')).toBeNull();

    const add = view.container.querySelector('.shell-bar button.shell-add');
    const search = view.container.querySelector('.shell-bar button[aria-label="Search"]');
    expect(add).not.toBeNull();
    expect(search).not.toBeNull();
    expect(add).not.toHaveAttribute('aria-current');

    const captured = vi.fn();
    const paletted = vi.fn();
    globalThis.addEventListener('superapp:capture', captured);
    globalThis.addEventListener('superapp:palette', paletted);
    fireEvent.click(add);
    fireEvent.click(search);
    expect(captured).toHaveBeenCalledTimes(1);
    expect(paletted).toHaveBeenCalledTimes(1);
    globalThis.removeEventListener('superapp:capture', captured);
    globalThis.removeEventListener('superapp:palette', paletted);
  });
});

describe('a swipe from the left edge, in the installed app', () => {
  it('closes an open sheet before it leaves the page, on the first page of a visit too', async () => {
    vi.stubGlobal('matchMedia', (q) => ({ matches: /standalone|coarse/.test(q), addEventListener() {}, removeEventListener() {} }));
    const before = history.state;
    history.replaceState({ idx: 0, sheet: 'sheet-test' }, '');
    const back = vi.spyOn(history, 'back').mockImplementation(() => {});
    renderAt('/schedules');
    const swipe = (type, x) => {
      const point = { clientX: x, clientY: 300 };
      fireEvent(document.body, Object.assign(new Event(type, { bubbles: true }),
        { touches: type === 'touchend' ? [] : [point], changedTouches: [point] }));
    };
    swipe('touchstart', 4);
    swipe('touchmove', 40);
    swipe('touchmove', 120);
    swipe('touchend', 120);
    expect(back).toHaveBeenCalledTimes(1);
    expect(document.title).toBe('Schedules · Super App');       // still here
    back.mockRestore();
    history.replaceState(before, '');
    vi.unstubAllGlobals();
  });

  it('closes a night or a restaurant, which has its own entry too', async () => {
    vi.stubGlobal('matchMedia', (q) => ({ matches: /standalone|coarse/.test(q), addEventListener() {}, removeEventListener() {} }));
    const before = history.state;
    history.replaceState({ idx: 0, detail: true }, '');
    const back = vi.spyOn(history, 'back').mockImplementation(() => {});
    renderAt('/schedules');
    for (const [type, x] of [['touchstart', 4], ['touchmove', 40], ['touchmove', 120], ['touchend', 120]]) {
      const point = { clientX: x, clientY: 300 };
      fireEvent(document.body, Object.assign(new Event(type, { bubbles: true }),
        { touches: type === 'touchend' ? [] : [point], changedTouches: [point] }));
    }
    expect(back).toHaveBeenCalledTimes(1);
    expect(document.title).toBe('Schedules · Super App');
    back.mockRestore();
    history.replaceState(before, '');
    vi.unstubAllGlobals();
  });
});

describe('a page reloaded with a sheet open', () => {
  it.each([
    [{ idx: 0, detail: true, sheet: 'sheet-before' }, 1],      // over a night: back onto it
    [{ idx: 0, sheet: 'sheet-before' }, 0],                    // anywhere else, as it was
    [{ idx: 0, detail: true }, 0],
  ])('%o steps back %i', (state, times) => {
    const before = history.state;
    history.replaceState(state, '');
    const back = vi.spyOn(history, 'back').mockImplementation(() => {});
    renderAt('/schedules');
    expect(back).toHaveBeenCalledTimes(times);
    back.mockRestore();
    history.replaceState(before, '');
  });
});
