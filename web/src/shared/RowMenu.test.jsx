/**
 * A row's own menu (roadmap X2, shared/RowMenu.jsx): a hold of about half a
 * second, a right click, or the context-menu key (Shift+F10) opens it; a
 * move or a scroll cancels the hold; the tap after a hold isn't a tap;
 * Escape closes it and the row has the keyboard again.
 */
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import RowMenu, { PRESS_CLASS, PRESS_MS, useRowMenu } from './RowMenu.jsx';

function List({ onOpen, onAct }) {
  const menu = useRowMenu();
  return (
    <>
      <ul>
        {['Coffee', 'Rent'].map((name) => (
          <li key={name}>
            <button type="button" className={`row ${PRESS_CLASS}`} {...menu.bind(name)} onClick={() => onOpen(name)}>
              {name}
            </button>
          </li>
        ))}
      </ul>
      <RowMenu menu={menu} label={menu.subject ? `${menu.subject}: actions` : ''} items={menu.subject ? [
        { label: 'Looked over', onAct: () => onAct('looked', menu.subject) },
        { label: 'Not recurring', onAct: () => onAct('not', menu.subject) },
        { label: 'Waiting…', disabled: true, onAct: () => onAct('never', menu.subject) },
      ] : []} />
    </>
  );
}

const touch = (el, type, x = 10, y = 10) => fireEvent[type](el, { pointerType: 'touch', isPrimary: true, clientX: x, clientY: y });

afterEach(() => vi.useRealTimers());

describe('RowMenu', () => {
  it('opens on a hold, swallows the tap that ends it, and runs an item', async () => {
    vi.useFakeTimers();
    const onOpen = vi.fn();
    const onAct = vi.fn();
    render(<List onOpen={onOpen} onAct={onAct} />);
    const row = screen.getByRole('button', { name: 'Coffee' });
    expect(row.classList.contains('row-press')).toBe(true);
    touch(row, 'pointerDown');
    act(() => { vi.advanceTimersByTime(PRESS_MS - 50); });
    expect(screen.queryByRole('menu')).toBeNull();
    act(() => { vi.advanceTimersByTime(60); });
    touch(row, 'pointerUp');
    fireEvent.click(row);
    expect(onOpen).not.toHaveBeenCalled();
    vi.useRealTimers();
    const menu = await screen.findByRole('menu', { name: 'Coffee: actions' });
    expect(row.hasAttribute('data-menu-open')).toBe(true);
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Not recurring' }));
    expect(onAct).toHaveBeenCalledWith('not', 'Coffee');
    await waitFor(() => expect(menu.isConnected).toBe(false));
    expect(row.hasAttribute('data-menu-open')).toBe(false);
    // The next tap is a tap again.
    fireEvent.click(row);
    expect(onOpen).toHaveBeenCalledWith('Coffee');
  });

  it('a finger that moves, lifts early or scrolls (pointercancel) opens nothing', () => {
    vi.useFakeTimers();
    render(<List onOpen={vi.fn()} onAct={vi.fn()} />);
    const row = screen.getByRole('button', { name: 'Rent' });
    touch(row, 'pointerDown', 10, 10);
    touch(row, 'pointerMove', 10, 30);
    act(() => { vi.advanceTimersByTime(PRESS_MS * 2); });
    touch(row, 'pointerDown');
    touch(row, 'pointerUp');
    act(() => { vi.advanceTimersByTime(PRESS_MS * 2); });
    touch(row, 'pointerDown');
    touch(row, 'pointerCancel');
    act(() => { vi.advanceTimersByTime(PRESS_MS * 2); });
    expect(screen.queryByRole('menu')).toBeNull();
    expect(row.hasAttribute('data-menu-open')).toBe(false);
  });

  it('a mouse never starts a hold; a right click opens it', async () => {
    vi.useFakeTimers();
    render(<List onOpen={vi.fn()} onAct={vi.fn()} />);
    const row = screen.getByRole('button', { name: 'Rent' });
    fireEvent.pointerDown(row, { pointerType: 'mouse', clientX: 1, clientY: 1 });
    act(() => { vi.advanceTimersByTime(PRESS_MS * 2); });
    expect(screen.queryByRole('menu')).toBeNull();
    vi.useRealTimers();
    const right = fireEvent.contextMenu(row);
    expect(right).toBe(false);                      // the browser's own menu is kept away
    expect(await screen.findByRole('menu', { name: 'Rent: actions' })).toBeTruthy();
  });

  it('the context-menu key and Shift+F10 open it; Escape closes it and focus goes back', async () => {
    const onAct = vi.fn();
    render(<List onOpen={vi.fn()} onAct={onAct} />);
    const row = screen.getByRole('button', { name: 'Coffee' });
    row.focus();
    fireEvent.keyDown(row, { key: 'ContextMenu' });
    const menu = await screen.findByRole('menu', { name: 'Coffee: actions' });
    expect(screen.getByRole('menuitem', { name: 'Waiting…' }).getAttribute('aria-disabled')).toBe('true');
    fireEvent.keyDown(menu, { key: 'Escape' });
    await waitFor(() => expect(screen.queryByRole('menu')).toBeNull());
    expect(document.activeElement).toBe(row);
    expect(onAct).not.toHaveBeenCalled();

    const rent = screen.getByRole('button', { name: 'Rent' });
    rent.focus();
    fireEvent.keyDown(rent, { key: 'F10', shiftKey: true });
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Looked over' }));
    expect(onAct).toHaveBeenCalledWith('looked', 'Rent');
    expect(document.activeElement).toBe(rent);
  });
});
