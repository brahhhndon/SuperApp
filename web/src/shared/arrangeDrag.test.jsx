/**
 * Hold and drag to rearrange (roadmap X1): where a drop puts a row, that a
 * drop is one save through the same store as Move up and Move down (so what
 * is hidden survives it), that the keyboard can carry a row, and that Escape
 * during a carry puts the row back without closing the sheet.
 */
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { arranged, placed, resetArrangements, useArrangement } from './arrange.js';
import ArrangeList, { HOLD_MS, HOLD_TOLERANCE_PX, announcementsFor, dropIndex } from './ArrangeList.jsx';
import ArrangeSheet from './ArrangeSheet.jsx';

const ITEMS = [{ id: 'a', name: 'A' }, { id: 'b', name: 'B' }, { id: 'c', name: 'C' }, { id: 'd', name: 'D' }];
const KEY = 'superapp.arrange.v1';

describe('a drop', () => {
  it('puts the row where it was let go, the rest closing up around it', () => {
    const list = arranged(ITEMS);
    expect(placed(list, 'a', 2)).toEqual(['b', 'c', 'a', 'd']);
    expect(placed(list, 'd', 0)).toEqual(['d', 'a', 'b', 'c']);
    expect(placed(list, 'c', 1)).toEqual(['a', 'c', 'b', 'd']);
  });

  it('leaves the order alone when it lands where it began, or off the list', () => {
    const list = arranged(ITEMS);
    expect(placed(list, 'b', 1)).toEqual(['a', 'b', 'c', 'd']);
    expect(placed(list, 'b', 9)).toEqual(['a', 'b', 'c', 'd']);
    expect(placed(list, 'b', -1)).toEqual(['a', 'b', 'c', 'd']);
    expect(placed(list, 'gone', 0)).toEqual(['a', 'b', 'c', 'd']);
  });

  it('lands on the place of the row it is over, or nowhere', () => {
    const all = arranged(ITEMS);
    expect(dropIndex(all, 'a', 'c')).toBe(2);
    expect(dropIndex(all, 'd', 'a')).toBe(0);
    expect(dropIndex(all, 'a', 'a')).toBeNull();
    expect(dropIndex(all, 'a', null)).toBeNull();
    expect(dropIndex(all, 'a', 'gone')).toBeNull();
  });

  it('is what a hold of about half a second picks up, allowing a little wobble', () => {
    expect(HOLD_MS).toBeGreaterThanOrEqual(400);
    expect(HOLD_MS).toBeLessThanOrEqual(500);
    expect(HOLD_TOLERANCE_PX).toBeGreaterThanOrEqual(5);
    expect(HOLD_TOLERANCE_PX).toBeLessThanOrEqual(8);
  });

  it('is told to a screen reader by name and place', () => {
    const say = announcementsFor(arranged(ITEMS));
    expect(say.onDragStart({ active: { id: 'b' } })).toBe('Picked up B. It is number 2 of 4.');
    expect(say.onDragEnd({ active: { id: 'b' }, over: { id: 'd' } })).toBe('B moved to number 4 of 4.');
    expect(say.onDragEnd({ active: { id: 'b' }, over: { id: 'b' } })).toBe('B stayed where it was.');
    expect(say.onDragCancel({ active: { id: 'b' } })).toBe('B went back where it was.');
  });
});

/*
 * jsdom lays nothing out, and dnd-kit decides where a row is from its box.
 * Each row is drawn 50px tall, one under the other, from its place in the
 * list (plus whatever dnd-kit has moved it by), so the keyboard sensor has
 * real places to step between.
 */
const ROW = 50;
beforeAll(() => {
  const real = Element.prototype.getBoundingClientRect;
  Element.prototype.getBoundingClientRect = function rect() {
    const row = this.closest?.('.arrange-row');
    const list = this.closest?.('.arrange-list');
    if (!row && !list) return real.call(this);
    const box = (top, height) => ({ x: 0, y: top, top, left: 0, right: 300, bottom: top + height, width: 300, height,
      toJSON() { return this; } });
    if (!row) return box(0, list.children.length * ROW);
    const index = [...row.parentElement.children].indexOf(row);
    const shift = Number(/translate3d\([^,]+,\s*(-?[\d.]+)px/.exec(row.style.transform || '')?.[1] || 0);
    return box(index * ROW + shift, ROW);
  };
  return () => { Element.prototype.getBoundingClientRect = real; };
});

beforeEach(() => { resetArrangements(); });
afterEach(() => { resetArrangements(); vi.restoreAllMocks(); });

function Arranged({ scope = 'drag', sheet = false, onClose = () => {} }) {
  const arrangement = useArrangement(scope, ITEMS);
  return (
    <>
      <p data-testid="shown">{arrangement.shown.map((i) => i.id).join('')}</p>
      {sheet
        ? <ArrangeSheet open onClose={onClose} title="Arrange it" label="Its parts" arrangement={arrangement} />
        : <ArrangeList label="Its parts" all={arrangement.all} onMove={arrangement.move} onPlace={arrangement.place}
          onHide={arrangement.setHidden} onReset={arrangement.reset} changed={arrangement.changed} />}
    </>
  );
}

const tick = () => act(() => new Promise((done) => { setTimeout(done, 0); }));
const press = async (target, code, key = code) => {
  fireEvent.keyDown(target, { code, key });
  await tick();
};

describe('carrying a row with the keyboard', () => {
  it('Space picks it up, the arrows move it, Space puts it down: one save, hidden kept', async () => {
    localStorage.setItem(KEY, JSON.stringify({ drag: { order: ['a', 'b', 'c', 'd'], hidden: ['c'] } }));
    resetArrangementsKeepingStorage();
    const writes = vi.spyOn(Storage.prototype, 'setItem');
    render(<Arranged />);
    const grip = screen.getByRole('button', { name: 'Drag A to reorder' });
    grip.focus();
    await press(grip, 'Space', ' ');
    await waitFor(() => expect(grip.getAttribute('aria-pressed')).toBe('true'));
    await press(document.activeElement, 'ArrowDown');
    await press(document.activeElement, 'ArrowDown');
    await press(document.activeElement, 'Space', ' ');
    await waitFor(() => expect(JSON.parse(localStorage.getItem(KEY)).drag.order).toEqual(['b', 'c', 'a', 'd']));
    expect(JSON.parse(localStorage.getItem(KEY)).drag.hidden).toEqual(['c']);
    expect(writes.mock.calls.filter(([key]) => key === KEY)).toHaveLength(1);
    expect(screen.getByTestId('shown').textContent).toBe('bad');
  });

  it('Escape puts it back and leaves the sheet open', async () => {
    const onClose = vi.fn();
    render(<Arranged sheet onClose={onClose} />);
    const grip = await screen.findByRole('button', { name: 'Drag B to reorder' });
    grip.focus();
    await press(grip, 'Space', ' ');
    await waitFor(() => expect(grip.getAttribute('aria-pressed')).toBe('true'));
    await press(document.activeElement, 'ArrowDown');
    await press(document.activeElement, 'Escape');
    await waitFor(() => expect(grip.getAttribute('aria-pressed')).toBeNull());
    expect(onClose).not.toHaveBeenCalled();
    expect(localStorage.getItem(KEY)).toBeNull();
    // With nothing carried, Escape closes the sheet as it always has.
    await press(document.activeElement, 'Escape');
    await waitFor(() => expect(onClose).toHaveBeenCalled());
  });
});

describe('carrying a row with a finger', () => {
  afterEach(() => { vi.useRealTimers(); });

  it('lifts it only after the hold, and a finger that moves first is a scroll', async () => {
    vi.useFakeTimers();
    render(<Arranged />);
    const grip = screen.getByRole('button', { name: 'Drag A to reorder' });
    const at = (y) => ({ touches: [{ clientX: 10, clientY: y }], changedTouches: [{ clientX: 10, clientY: y }] });

    fireEvent.touchStart(grip, at(10));
    act(() => { vi.advanceTimersByTime(HOLD_MS - 50); });
    expect(grip.getAttribute('aria-pressed')).toBeNull();
    act(() => { vi.advanceTimersByTime(60); });
    expect(grip.getAttribute('aria-pressed')).toBe('true');
    fireEvent.touchEnd(grip, at(10)); // Touch events stay with the element the finger landed on.
    act(() => { vi.runOnlyPendingTimers(); });
    expect(grip.getAttribute('aria-pressed')).toBeNull();

    // Moving past the tolerance before the hold is up gives the touch back.
    fireEvent.touchStart(grip, at(10));
    fireEvent.touchMove(grip, at(10 + HOLD_TOLERANCE_PX + 10));
    act(() => { vi.advanceTimersByTime(HOLD_MS + 50); });
    expect(grip.getAttribute('aria-pressed')).toBeNull();
    expect(localStorage.getItem(KEY)).toBeNull();
  });
});

describe('the grip', () => {
  it('is on every row, takes the touch itself, and is ignored by the sheet’s swipe', () => {
    render(<Arranged />);
    const grips = screen.getAllByRole('button', { name: /^Drag . to reorder$/ });
    expect(grips).toHaveLength(4);
    for (const grip of grips) expect(grip.hasAttribute('data-base-ui-swipe-ignore')).toBe(true);
    // Move up and Move down are still there: the tap alternative.
    expect(screen.getByRole('button', { name: 'Move B up' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Move B down' })).toBeTruthy();
  });
});

function resetArrangementsKeepingStorage() {
  const kept = localStorage.getItem(KEY);
  resetArrangements();
  if (kept !== null) localStorage.setItem(KEY, kept);
}
