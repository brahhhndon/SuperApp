import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { resetArrangements } from './arrange.js';
import { ShellArrangeContext, menuGroups } from './arrangeRegistry.js';
import BottomNav from './BottomNav.jsx';
import DisplayMenu from './DisplayMenu.jsx';
import MenuActions from './MenuActions.jsx';
import NeedsActions, { NeedsTitle, splitActions } from './NeedsActions.jsx';
import SectionTabs from './SectionTabs.jsx';
import { AWAY, nextAway, watchTabsAway } from './tabsAway.js';

/* The phone's navigation, Robin's Nov 24 round: the tab row stays in reach,
   Recipe Box's bar is gone into the Display menu, and Needs you is one row of
   answers under a title that opens the item. */

beforeEach(() => {
  resetArrangements();
  globalThis.fetch = vi.fn().mockResolvedValue({ ok: true, status: 200, statusText: 'OK', json: () => Promise.resolve({}) });
});
afterEach(() => {
  resetArrangements();
  document.documentElement.removeAttribute(AWAY);
  vi.restoreAllMocks();
});

describe('the tab row tucks away while the page scrolls down', () => {
  it('hides only once pinned and moved far enough down, and shows on a scroll up or at the top', () => {
    expect(nextAway({ away: false, travel: 40, y: 400, pinned: true })).toBe(true);
    // Still in the page's flow: hiding it would pull it up over what is above.
    expect(nextAway({ away: false, travel: 40, y: 400, pinned: false })).toBe(false);
    // A thumb resting on the glass does not flicker it.
    expect(nextAway({ away: false, travel: 4, y: 400, pinned: true })).toBe(false);
    expect(nextAway({ away: true, travel: -4, y: 400, pinned: true })).toBe(true);
    expect(nextAway({ away: true, travel: -20, y: 400, pinned: true })).toBe(false);
    expect(nextAway({ away: true, travel: 40, y: 0, pinned: true })).toBe(false);
  });

  it('sets and clears the root attribute as the page scrolls', () => {
    const row = document.createElement('nav');
    row.className = 'section-tabs';
    document.body.append(row);
    // jsdom lays nothing out, so the row reads as pinned (top 0 under a bar of 0).
    vi.spyOn(row, 'getBoundingClientRect').mockReturnValue({ top: 0 });
    const frames = [];
    const listeners = new Set();
    const win = {
      document, scrollY: 0, getComputedStyle: (el) => window.getComputedStyle(el),
      addEventListener: (type, fn) => listeners.add(fn), removeEventListener: (type, fn) => listeners.delete(fn),
      requestAnimationFrame: (fn) => frames.push(fn), cancelAnimationFrame: () => {},
    };
    const stop = watchTabsAway(win);
    const scrollTo = (y) => {
      win.scrollY = y;
      listeners.forEach((fn) => fn());
      frames.splice(0).forEach((fn) => fn());
    };
    scrollTo(200);
    expect(document.documentElement.hasAttribute(AWAY)).toBe(true);
    scrollTo(190);
    expect(document.documentElement.hasAttribute(AWAY)).toBe(true);
    scrollTo(170);
    expect(document.documentElement.hasAttribute(AWAY)).toBe(false);
    scrollTo(400);
    stop();
    expect(document.documentElement.hasAttribute(AWAY)).toBe(false);
    row.remove();
  });

  it('publishes the row height for a section bar to sit under, and takes it back', () => {
    const { unmount } = render(
      <MemoryRouter><SectionTabs label="Money" tabs={[{ id: 'a', label: 'A' }]} current="a" onChoose={() => {}} /></MemoryRouter>,
    );
    expect(document.documentElement.style.getPropertyValue('--section-tabs-h')).toBe('0px');
    unmount();
    expect(document.documentElement.style.getPropertyValue('--section-tabs-h')).toBe('');
  });
});

describe('the bottom bar', () => {
  function Where() {
    const location = useLocation();
    return <p data-testid="where">{location.pathname}</p>;
  }

  it('tapping the tab you are on goes back to the top, and does not leave the page', () => {
    const scrollTo = vi.fn();
    vi.stubGlobal('scrollTo', scrollTo);
    document.documentElement.setAttribute(AWAY, '');
    render(
      <MemoryRouter initialEntries={['/money/x']}>
        <BottomNav themeLabel="Dark" onCycleTheme={() => {}} />
        <Routes><Route path="*" element={<Where />} /></Routes>
      </MemoryRouter>,
    );
    fireEvent.click(screen.getByRole('link', { name: 'Money' }));
    expect(scrollTo).toHaveBeenCalledWith(expect.objectContaining({ top: 0 }));
    expect(screen.getByTestId('where')).toHaveTextContent('/money/x');
    expect(document.documentElement.hasAttribute(AWAY)).toBe(false);
    vi.unstubAllGlobals();
  });

  it('another tab still goes there', () => {
    render(
      <MemoryRouter initialEntries={['/money']}>
        <BottomNav themeLabel="Dark" onCycleTheme={() => {}} />
        <Routes><Route path="*" element={<Where />} /></Routes>
      </MemoryRouter>,
    );
    fireEvent.click(screen.getByRole('link', { name: 'Date Night' }), { detail: 1 });
    expect(screen.getByTestId('where')).toHaveTextContent('/dining');
  });
});

describe("a section's occasional actions", () => {
  it('are in the Display menu under the section, ahead of Layout', async () => {
    const run = vi.fn();
    render(
      <MemoryRouter>
        <ShellArrangeContext.Provider value>
          <DisplayMenu />
          <MenuActions group="Recipe Box" actions={[{ id: 'audit', title: 'Audit all', run }]} />
        </ShellArrangeContext.Provider>
      </MemoryRouter>,
    );
    expect(screen.queryByRole('button', { name: 'Audit all' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Display' }));
    const group = await screen.findByRole('group', { name: 'Recipe Box' });
    fireEvent.click(group.querySelector('button'));
    expect(run).toHaveBeenCalledTimes(1);
  });

  it('are a plain row outside the frame, so they can still be reached', () => {
    const run = vi.fn();
    render(<MenuActions group="Recipe Box" actions={[{ id: 'export', title: 'Export', run }]} />);
    fireEvent.click(screen.getByRole('button', { name: 'Export' }));
    expect(run).toHaveBeenCalled();
  });

  it('order: a section group first, Layout last', () => {
    expect(menuGroups([{ id: 'a' }, { id: 'b', group: 'Recipe Box' }]).map(([name]) => name))
      .toEqual(['Recipe Box', 'Layout']);
  });
});

describe('Needs you', () => {
  const item = {
    id: 'money:maybe-sub:1', title: '1Password, $47.88 a year?', level: 'fyi',
    actions: [{ label: 'Open', href: '/money#recurring' }, { label: 'Yes, it is', op: 'money-sub-yes' }, { label: "No, it isn't", op: 'money-sub-no' }],
  };

  it('splits the way in from the answers', () => {
    const { open, answers } = splitActions(item);
    expect(open.href).toBe('/money#recurring');
    expect(answers.map((a) => a.label)).toEqual(['Yes, it is', "No, it isn't"]);
  });

  it('opens from its title, with only the answers as buttons, side by side at one width', () => {
    function Page() {
      return (
        <>
          <NeedsTitle item={item}>{item.title}</NeedsTitle>
          <NeedsActions item={item} answersOnly />
        </>
      );
    }
    render(
      <MemoryRouter initialEntries={['/today']}>
        <Routes>
          <Route path="/today" element={<Page />} />
          <Route path="/money" element={<p>Money page</p>} />
        </Routes>
      </MemoryRouter>,
    );
    expect(screen.queryByRole('button', { name: 'Open' })).toBeNull();
    const row = screen.getByRole('button', { name: 'Yes, it is' }).parentElement;
    expect(row).toHaveClass('is-answers');
    expect(row.style.getPropertyValue('--answers')).toBe('2');
    fireEvent.click(screen.getByRole('button', { name: /1Password/ }));
    expect(screen.getByText('Money page')).toBeInTheDocument();
  });
});
