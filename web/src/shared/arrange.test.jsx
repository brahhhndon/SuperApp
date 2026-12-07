/**
 * Arranging a screen: your order and what is hidden, kept on this device; an
 * item added later still appears; the last one cannot be hidden; and the
 * Arrange list does it all by tap.
 */
import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { arranged, moved, resetArrangements } from './arrange.js';
import ArrangeList from './ArrangeList.jsx';

const ITEMS = [{ id: 'a', name: 'A' }, { id: 'b', name: 'B' }, { id: 'c', name: 'C' }];

beforeEach(() => { resetArrangements(); });
afterEach(() => { resetArrangements(); });

describe('the order', () => {
  it('is the code’s until you change it', () => {
    expect(arranged(ITEMS, undefined).map((i) => i.id)).toEqual(['a', 'b', 'c']);
  });

  it('starts an item hidden until you show it, and then keeps what you chose', () => {
    const items = [...ITEMS, { id: 'past', name: 'Past', startHidden: true }];
    expect(arranged(items, undefined).map((i) => i.hidden)).toEqual([false, false, false, true]);
    // Shown once: your saved order now names it, so it stays shown.
    expect(arranged(items, { order: ['a', 'b', 'c', 'past'], hidden: [] }).at(-1).hidden).toBe(false);
    // An order saved before the item existed: it arrives as it starts, hidden.
    expect(arranged(items, { order: ['c', 'a', 'b'], hidden: [] }).at(-1)).toMatchObject({ id: 'past', hidden: true });
  });

  it('keeps yours, adds new ones at the end, and forgets ones that are gone', () => {
    const out = arranged([...ITEMS, { id: 'd', name: 'D' }], { order: ['c', 'gone', 'a'], hidden: ['a', 'gone'] });
    expect(out.map((i) => [i.id, i.hidden])).toEqual([['c', false], ['a', true], ['b', false], ['d', false]]);
  });

  it('moves one step at a time and stops at the ends', () => {
    const list = arranged(ITEMS);
    expect(moved(list, 'b', -1)).toEqual(['b', 'a', 'c']);
    expect(moved(list, 'a', -1)).toEqual(['a', 'b', 'c']);
    expect(moved(list, 'c', 1)).toEqual(['a', 'b', 'c']);
  });
});

describe('ArrangeList', () => {
  it('will not hide the last one shown, and says how many show', () => {
    const all = [{ id: 'a', name: 'A', hidden: false }, { id: 'b', name: 'B', hidden: true }];
    const onHide = vi.fn();
    render(<ArrangeList label="Things" all={all} onMove={() => {}} onHide={onHide} onReset={() => {}} changed />);
    expect(screen.getByRole('switch', { name: 'Show A' }).disabled).toBe(true);
    // The note, not dnd-kit's own live region for drags (also a status).
    expect(screen.getByText(/1 of 2 shown/).getAttribute('role')).toBe('status');
    expect(screen.getByRole('button', { name: 'Move A up' }).disabled).toBe(true);
    fireEvent.click(screen.getByRole('switch', { name: 'Show B' }));
    expect(onHide).toHaveBeenCalledWith('b', false);
    expect(screen.getByRole('button', { name: 'Back to the usual order' }).disabled).toBe(false);
  });

  it('without onMove only shows and hides: no grips, no Move buttons (Today, whose order is the clock\'s)', () => {
    const all = [{ id: 'a', name: 'A', hidden: false }, { id: 'b', name: 'B', hidden: true }];
    const onHide = vi.fn();
    render(<ArrangeList label="Things" all={all} onHide={onHide} onReset={() => {}} changed />);
    expect(screen.queryByRole('button', { name: /^Move / })).toBeNull();
    expect(screen.queryByRole('button', { name: /^Drag / })).toBeNull();
    fireEvent.click(screen.getByRole('switch', { name: 'Show B' }));
    expect(onHide).toHaveBeenCalledWith('b', false);
    expect(screen.getByRole('button', { name: 'Show all' }).disabled).toBe(false);
  });

  it('keeps the same rows and buttons whether or not anything changed', () => {
    const all = [{ id: 'a', name: 'A', hidden: false }];
    render(<ArrangeList label="Things" all={all} onMove={() => {}} onHide={() => {}} onReset={() => {}}
      changed={false} />);
    expect(screen.getByRole('button', { name: 'Back to the usual order' }).disabled).toBe(true);
  });
});
