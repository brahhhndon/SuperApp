/**
 * The desktop sidebar (DESIGN.md §5): two levels, the sections and the open
 * section's own tabs, taken from its SectionTabs so the two never disagree;
 * open or collapsed per device, stamped on <html> for the stylesheet; and a
 * key press never animates it.
 */
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import Sidebar, { SidebarToggle, SidebarView } from './Sidebar.jsx';
import SectionTabs from './SectionTabs.jsx';
import { readSidebar, resetSidebar, setSidebar, settleSidebar } from './sidebar.js';

const TABS = [{ id: 'overview', label: 'Overview' }, { id: 'activity', label: 'Activity', count: 3 }];

function paint(path, children = null) {
  history.replaceState(null, '', path);
  return render(
    <MemoryRouter initialEntries={[path]}>
      <SidebarToggle />
      <Sidebar />
      {children}
    </MemoryRouter>,
  );
}

const side = () => screen.getByRole('navigation', { name: 'Sections' });

beforeEach(() => resetSidebar());
afterEach(() => resetSidebar());

describe('Sidebar', () => {
  it('lists Today and every section, the current one marked as the page', () => {
    paint('/today');
    const links = within(side()).getAllByRole('link');
    expect(links.map((a) => a.textContent)).toEqual(
      ['Today', 'Date Night', 'Recipe Box', 'NYC Today', 'Career', 'Trip', 'Money']);
    expect(within(side()).getByRole('link', { name: 'Today' })).toHaveAttribute('aria-current', 'page');
    expect(within(side()).getByRole('link', { name: 'Career' })).not.toHaveAttribute('aria-current');
  });

  it('shows the open section’s own tabs as its second level, and a choice there goes to the section', () => {
    const choose = vi.fn();
    paint('/money', <SectionTabs label="Money" tabs={TABS} current="overview" onChoose={choose} />);
    const sub = within(side()).getByRole('list', { name: 'Money' });
    const overview = within(sub).getByRole('link', { name: 'Overview' });
    expect(overview).toHaveAttribute('aria-current', 'page');
    expect(overview).toHaveAttribute('href', '/money#overview');
    expect(within(sub).getByRole('link', { name: /Activity/ })).toHaveTextContent('Activity3');
    // The section is the page's parent while one of its tabs is the page.
    expect(within(side()).getByRole('link', { name: 'Money' })).toHaveAttribute('aria-current', 'true');
    fireEvent.click(within(sub).getByRole('link', { name: /Activity/ }));
    expect(choose).toHaveBeenCalledWith('activity');
  });

  it('a modified click is left to the browser (a new tab)', () => {
    const choose = vi.fn();
    paint('/money', <SectionTabs label="Money" tabs={TABS} current="overview" onChoose={choose} />);
    fireEvent.click(within(side()).getByRole('link', { name: /Activity/ }), { metaKey: true });
    expect(choose).not.toHaveBeenCalled();
  });

  it('has no second level for a section without tabs, or once they are gone', () => {
    const { rerender } = paint('/money', <SectionTabs label="Money" tabs={TABS} current="overview" onChoose={() => {}} />);
    expect(within(side()).queryByRole('list', { name: 'Money' })).toBeTruthy();
    rerender(<MemoryRouter initialEntries={['/money']}><Sidebar /></MemoryRouter>);
    expect(within(side()).queryByRole('list', { name: 'Money' })).toBeNull();
  });

  it('collapses to a rail, remembered on this device and stamped for the stylesheet', () => {
    paint('/career');
    const toggle = screen.getByRole('button', { name: 'Sidebar' });
    expect(toggle).toHaveAttribute('aria-expanded', 'true');
    fireEvent.click(toggle, { detail: 1 });
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    expect(localStorage.getItem('super-app:sidebar')).toBe('collapsed');
    expect(document.documentElement.dataset.sidebar).toBe('collapsed');
    expect(side()).toHaveClass('is-collapsed');
    // Each icon is still named.
    expect(within(side()).getByRole('link', { name: 'Career' })).toHaveAttribute('title', 'Career');
    fireEvent.click(toggle, { detail: 1 });
    expect(localStorage.getItem('super-app:sidebar')).toBeNull();
    expect(document.documentElement.hasAttribute('data-sidebar')).toBe(false);
  });

  it('settles in from a pointer, and cuts from a key', () => {
    paint('/career');
    const toggle = screen.getByRole('button', { name: 'Sidebar' });
    fireEvent.click(toggle, { detail: 0 });
    expect(side()).not.toHaveAttribute('data-moved');
    fireEvent.click(toggle, { detail: 1 });
    expect(side()).toHaveAttribute('data-moved');
    // jsdom has no AnimationEvent, so React listens under another name there;
    // the handler is what the animation's end calls.
    act(() => settleSidebar());
    expect(side()).not.toHaveAttribute('data-moved');
  });

  it('reads an unreadable or unknown stored value as open', () => {
    localStorage.setItem('super-app:sidebar', 'sideways');
    expect(readSidebar()).toBe('open');
    act(() => setSidebar('nonsense'));
    expect(readSidebar()).toBe('open');
  });

  it('a specimen draws from props alone (/__states)', () => {
    render(
      <MemoryRouter>
        <SidebarView id="x" label="Specimen" current="trip"
          tabs={{ label: 'Trip', current: 'book', tabs: [{ id: 'plan', label: 'Plan' }, { id: 'book', label: 'Book', count: 4 }] }} />
      </MemoryRouter>,
    );
    const nav = screen.getByRole('navigation', { name: 'Specimen' });
    expect(within(nav).getByRole('link', { name: /Book/ })).toHaveAttribute('aria-current', 'page');
  });
});
