import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import ArrangeButton from './ArrangeButton.jsx';
import { resetArrangements, useArrangement } from './arrange.js';
import { ShellArrangeContext } from './arrangeRegistry.js';
import BottomNav from './BottomNav.jsx';
import DisplayMenu from './DisplayMenu.jsx';
import InfoHint from './InfoHint.jsx';

beforeEach(() => {
  resetArrangements();
  globalThis.fetch = vi.fn().mockResolvedValue({
    ok: true,
    status: 200,
    statusText: 'OK',
    json: () => Promise.resolve({}),
  });
});

afterEach(() => {
  resetArrangements();
  vi.restoreAllMocks();
});

describe('InfoHint', () => {
  it('opens on click, closes on Escape and returns focus to the trigger', () => {
    render(
      <InfoHint label="How speeds work" title="Speeds">
        <p>Patterns, not guarantees.</p>
      </InfoHint>,
    );
    const trigger = screen.getByRole('button', { name: 'How speeds work' });
    expect(trigger).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByRole('dialog')).toBeNull();

    fireEvent.click(trigger);
    expect(trigger).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByRole('dialog', { name: 'Speeds' })).toHaveTextContent('Patterns, not guarantees.');

    fireEvent.keyDown(document, { key: 'Escape' });
    expect(trigger).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(document.activeElement).toBe(trigger);
  });

  it('closes on outside pointerdown', () => {
    render(
      <div>
        <button type="button">Outside</button>
        <InfoHint label="Help" title="Help"><p>Details</p></InfoHint>
      </div>,
    );
    fireEvent.click(screen.getByRole('button', { name: 'Help' }));
    expect(screen.getByRole('dialog', { name: 'Help' })).toBeInTheDocument();
    fireEvent.pointerDown(screen.getByRole('button', { name: 'Outside' }));
    expect(screen.queryByRole('dialog')).toBeNull();
  });
});

describe('Shell-hosted Arrange', () => {
  const ITEMS = [{ id: 'a', name: 'First' }, { id: 'b', name: 'Second' }];

  function HostedScreen() {
    const arrangement = useArrangement('wave1-hosted', ITEMS);
    return (
      <MemoryRouter initialEntries={['/today']}>
        <ShellArrangeContext.Provider value>
          <DisplayMenu />
          <ArrangeButton arrangement={arrangement} title="Arrange Today" label="Today's blocks" />
        </ShellArrangeContext.Provider>
      </MemoryRouter>
    );
  }

  it('hides the floating Arrange button on the canvas and surfaces it inside DisplayMenu', async () => {
    const { container } = render(<HostedScreen />);
    expect(container.querySelector('.arrange-open')).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: 'Display' }));
    const item = await screen.findByRole('button', { name: 'Arrange Today' });
    expect(item).toBeInTheDocument();
  });
});

describe('BottomNav', () => {
  it('renders 4 pinned sections plus More, and opens the More sheet with extra sections and tools', async () => {
    const onCycleTheme = vi.fn();
    render(
      <MemoryRouter initialEntries={['/dining']}>
        <BottomNav themeLabel="Dark" onCycleTheme={onCycleTheme} />
      </MemoryRouter>,
    );
    const nav = screen.getByRole('navigation', { name: 'Primary' });
    expect(nav.querySelector('.shell-dock-item.is-active')).toHaveAttribute('data-for', 'dining');

    fireEvent.click(screen.getByRole('button', { name: 'More' }));
    await waitFor(() => expect(screen.getByRole('link', { name: /Trip/ })).toBeInTheDocument());
    expect(screen.getByRole('link', { name: /NYC Today/ })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /Career/ })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /Schedules/ })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Appearance/ }));
    expect(onCycleTheme).toHaveBeenCalledTimes(1);
  });
});
