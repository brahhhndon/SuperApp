/**
 * The shared swipe (useSwipe.js) and the row it powers (SwipeRow.jsx): only
 * a sideways move counts, the screen's edges are iOS's, a swipe never also
 * clicks, and every action is reachable without swiping.
 */
import { fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import SwipeRow from './SwipeRow.jsx';
import { useSwipe } from './useSwipe.js';

function Pad({ onLeft, onRight, onLink }) {
  const swipe = useSwipe({ onLeft, onRight });
  return (
    <div data-testid="pad" {...swipe}>
      <a href="#x" onClick={(e) => { e.preventDefault(); onLink(); }}>A link</a>
      <input aria-label="A field" />
    </div>
  );
}

const drag = (el, from, to) => {
  fireEvent.pointerDown(el, { clientX: from[0], clientY: from[1], pointerType: 'touch' });
  fireEvent.pointerUp(el, { clientX: to[0], clientY: to[1], pointerType: 'touch' });
};

describe('the swipe', () => {
  it('a sideways move is a swipe; a scroll is not', () => {
    const onLeft = vi.fn();
    const onRight = vi.fn();
    render(<Pad onLeft={onLeft} onRight={onRight} onLink={() => {}} />);
    const pad = screen.getByTestId('pad');
    drag(pad, [300, 100], [180, 110]);
    drag(pad, [180, 100], [300, 90]);
    drag(pad, [200, 100], [170, 300]);          // mostly down: a scroll
    drag(pad, [200, 100], [180, 100]);          // too short
    expect(onLeft).toHaveBeenCalledTimes(1);
    expect(onRight).toHaveBeenCalledTimes(1);
  });

  it('leaves the edges to iOS Back, and fields alone', () => {
    const onRight = vi.fn();
    render(<Pad onRight={onRight} onLink={() => {}} />);
    drag(screen.getByTestId('pad'), [10, 100], [200, 100]);
    drag(screen.getByLabelText('A field'), [100, 100], [300, 100]);
    expect(onRight).not.toHaveBeenCalled();
  });

  it('a swipe that ends on a link does not follow it', () => {
    const onLink = vi.fn();
    render(<Pad onLeft={() => {}} onLink={onLink} />);
    const link = screen.getByRole('link', { name: 'A link' });
    drag(link, [300, 100], [150, 100]);
    fireEvent.click(link);
    expect(onLink).not.toHaveBeenCalled();
    fireEvent.click(link);                        // the next tap is a tap
    expect(onLink).toHaveBeenCalledTimes(1);
  });
});

describe('a row with swipe actions', () => {
  const actions = (onBooked, onRemove) => [
    { label: 'Booked', onAct: onBooked }, { label: 'Remove', tone: 'critical', onAct: onRemove }];

  it('reveals its actions on a swipe left, and runs one on a tap', async () => {
    const onRemove = vi.fn();
    render(<SwipeRow label="Lilia" actions={actions(() => {}, onRemove)}><span>Lilia · Sat</span></SwipeRow>);
    expect(screen.queryByRole('group', { name: 'Actions for Lilia' })).toBeNull();
    drag(screen.getByText('Lilia · Sat'), [300, 50], [150, 50]);
    await userEvent.click(screen.getByRole('button', { name: 'Remove' }));
    expect(onRemove).toHaveBeenCalled();
    expect(screen.queryByRole('group', { name: 'Actions for Lilia' })).toBeNull();
  });

  it('has a More button for the same actions, without swiping', async () => {
    render(<SwipeRow label="Lilia" actions={actions(() => {}, () => {})}><span>Lilia</span></SwipeRow>);
    await userEvent.click(screen.getByRole('button', { name: 'More actions for Lilia' }));
    expect(screen.getByRole('group', { name: 'Actions for Lilia' })).toBeInTheDocument();
    fireEvent.keyDown(globalThis, { key: 'Escape' });
    expect(screen.queryByRole('group', { name: 'Actions for Lilia' })).toBeNull();
  });

  it('a swipe right runs onSwipeRight while shut, and only shuts the actions while open', () => {
    const onSwipeRight = vi.fn();
    render(<SwipeRow label="Lilia" onSwipeRight={onSwipeRight} actions={actions(() => {}, () => {})}><span>Lilia</span></SwipeRow>);
    const row = screen.getByText('Lilia');
    drag(row, [300, 50], [150, 50]);
    expect(screen.getByRole('group', { name: 'Actions for Lilia' })).toBeInTheDocument();
    drag(row, [150, 50], [300, 50]);
    expect(screen.queryByRole('group', { name: 'Actions for Lilia' })).toBeNull();
    expect(onSwipeRight).not.toHaveBeenCalled();
    drag(row, [150, 50], [300, 50]);
    expect(onSwipeRight).toHaveBeenCalledTimes(1);
  });

  it('adds no More button when the row already shows its actions', () => {
    render(<SwipeRow alsoInRow label="Lilia" actions={actions(() => {}, () => {})}><span>Lilia</span></SwipeRow>);
    expect(screen.queryByRole('button', { name: /More actions/ })).toBeNull();
  });
});
