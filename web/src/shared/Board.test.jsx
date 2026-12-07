/**
 * Boards: a screen's panels, arranged on a computer and kept on the device.
 */
import { fireEvent, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import Board, { arrange, placed, readLayout } from './Board.jsx';

function memory() {
  const data = new Map();
  return { getItem: (k) => data.get(k) ?? null, setItem: (k, v) => data.set(k, v), removeItem: (k) => data.delete(k) };
}

const PANELS = [
  { id: 'cal', title: 'Calendar', size: 'half', node: <p>calendar</p> },
  { id: 'night', title: 'Night', size: 'half', node: <p>night</p> },
  { id: 'alarms', title: 'Alarms', node: <p>alarms</p> },
  { id: 'quiet', title: 'Quiet', node: null },
];

const order = () => [...document.querySelectorAll('.board-cell')].map((c) => c.getAttribute('data-panel'));

describe('the order', () => {
  it('keeps a saved order and adds panels it has never seen at the end', () => {
    expect(arrange(PANELS, { order: ['alarms', 'gone', 'cal'], sizes: {}, hidden: [] }).map((p) => p.id))
      .toEqual(['alarms', 'cal', 'night', 'quiet']);
  });

  it('places beside the target, leaving hidden panels where they were', () => {
    expect(placed(['a', 'h', 'b', 'c'], 'c', 'b')).toEqual(['a', 'h', 'c', 'b']);
    expect(placed(['a', 'h', 'b'], 'a', 'b', true)).toEqual(['h', 'b', 'a']);
  });
});

describe('a board', () => {
  it('shows panels at their sizes, hides empty ones until arranging', async () => {
    render(<Board id="t" label="Test" panels={PANELS} storage={memory()} />);
    expect(order()).toEqual(['cal', 'night', 'alarms', 'quiet']);
    expect(document.querySelector('[data-panel="cal"]').style.gridColumn).toBe('span 6');
    expect(document.querySelector('[data-panel="alarms"]').style.gridColumn).toBe('span 4');
    expect(screen.queryByText('Calendar')).toBeNull(); // no chrome until Arrange
    await userEvent.click(screen.getByRole('button', { name: 'Arrange' }));
    expect(screen.getByText('Quiet')).toBeTruthy();
  });

  it('sizes, moves, hides and restores, and keeps it on the device', async () => {
    const store = memory();
    const { unmount } = render(<Board id="t" label="Test" panels={PANELS} storage={store} />);
    await userEvent.click(screen.getByRole('button', { name: 'Arrange' }));
    await userEvent.click(screen.getByRole('radio', { name: 'Alarms: the full width' }));
    await userEvent.click(screen.getByRole('button', { name: 'Move Alarms earlier' }));
    await userEvent.click(screen.getByRole('button', { name: 'Hide Calendar' }));
    expect(order()).toEqual(['alarms', 'night', 'quiet']);
    expect(document.querySelector('[data-panel="alarms"]').style.gridColumn).toBe('span 12');
    unmount();

    render(<Board id="t" label="Test" panels={PANELS} storage={store} />);
    expect(order()).toEqual(['alarms', 'night', 'quiet']);
    expect(readLayout('t', store).hidden).toEqual(['cal']);
    await userEvent.click(screen.getByRole('button', { name: 'Arrange' }));
    await userEvent.click(screen.getByRole('button', { name: '+ Calendar' }));
    expect(order()).toContain('cal');
    await userEvent.click(screen.getByRole('button', { name: 'Reset' }));
    expect(order()).toEqual(['cal', 'night', 'alarms', 'quiet']);
    expect(store.getItem('super-app:board:t')).toBeNull();
  });

  it('a dragged panel lands before the one it is dropped on', async () => {
    render(<Board id="t" label="Test" panels={PANELS} storage={memory()} />);
    await userEvent.click(screen.getByRole('button', { name: 'Arrange' }));
    const data = { value: '', setData(_, v) { this.value = v; }, getData() { return this.value; } };
    const bar = within(document.querySelector('[data-panel="alarms"]')).getByText('Alarms').parentElement;
    fireEvent.dragStart(bar, { dataTransfer: data });
    fireEvent.dragOver(document.querySelector('[data-panel="cal"]'), { dataTransfer: data });
    fireEvent.drop(document.querySelector('[data-panel="cal"]'), { dataTransfer: data });
    expect(order()).toEqual(['alarms', 'cal', 'night', 'quiet']);
  });
});

describe('a packed board', () => {
  // jsdom has no layout: a stand-in ResizeObserver that reports each watched cell once, at a height we choose.
  const heights = { cal: 300, night: 120 };
  const original = globalThis.ResizeObserver;
  afterEach(() => { globalThis.ResizeObserver = original; vi.restoreAllMocks(); });
  const watch = () => {
    globalThis.ResizeObserver = class {
      constructor(callback) { this.callback = callback; }
      observe(target) { this.callback([{ target }]); }
      disconnect() {}
    };
    vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(function height() {
      const h = heights[this.getAttribute?.('data-panel')] ?? 50;
      return { height: h, width: 100, top: 0, left: 0, right: 100, bottom: h, x: 0, y: 0, toJSON() {} };
    });
  };

  it('counts in fine rows and gives each panel as many as it is tall, with the gap under it', () => {
    watch();
    const { container } = render(<Board id="p" label="Packed" panels={PANELS} storage={memory()} pack />);
    const grid = container.querySelector('.board-grid');
    expect(grid.classList.contains('is-packed')).toBe(true);
    expect(grid.style.gridAutoRows).toBe('1px');
    // jsdom reads the grid's column gap as nothing, so a row for each pixel of height.
    expect(document.querySelector('[data-panel="cal"]').style.gridRowEnd).toBe('span 300');
    expect(document.querySelector('[data-panel="night"]').style.gridRowEnd).toBe('span 120');
  });

  it('leaves a board that is not packed on its own rows', () => {
    watch();
    const { container } = render(<Board id="p" label="Plain" panels={PANELS} storage={memory()} />);
    expect(container.querySelector('.board-grid').classList.contains('is-packed')).toBe(false);
    expect(document.querySelector('[data-panel="cal"]').style.gridRowEnd).toBe('');
  });

  it('draws a packed board where nothing can be measured', () => {
    delete globalThis.ResizeObserver;
    render(<Board id="p" label="Packed" panels={PANELS} storage={memory()} pack />);
    expect(order()).toEqual(['cal', 'night', 'alarms', 'quiet']);
  });
});
