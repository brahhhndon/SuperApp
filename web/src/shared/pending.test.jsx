/**
 * Pending (DESIGN.md §6): nothing for 200ms, then shown for at least 400ms.
 */
import { act, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import Pending, { usePending } from './Pending.jsx';
import Problem, { DEMO_GAP } from '../sections/money/Problem.jsx';

function Screen({ busy }) {
  const waiting = usePending(busy);
  return waiting ? <Pending label="Reading Money" /> : <p>{busy ? 'blank' : 'done'}</p>;
}

beforeEach(() => { vi.useFakeTimers(); });
afterEach(() => { vi.useRealTimers(); });

describe('usePending', () => {
  it('shows nothing for a read that comes back inside 200ms', () => {
    const { rerender } = render(<Screen busy />);
    act(() => { vi.advanceTimersByTime(150); });
    expect(screen.queryByRole('status')).toBeNull();
    rerender(<Screen busy={false} />);
    act(() => { vi.advanceTimersByTime(500); });
    expect(screen.queryByRole('status')).toBeNull();
    expect(screen.getByText('done')).toBeTruthy();
  });

  it('once shown, stays at least 400ms even if the data came back at once', () => {
    const { rerender } = render(<Screen busy />);
    act(() => { vi.advanceTimersByTime(200); });
    expect(screen.getByRole('status').textContent).toBe('Reading Money…');
    rerender(<Screen busy={false} />);
    act(() => { vi.advanceTimersByTime(300); });
    expect(screen.getByRole('status')).toBeTruthy();
    act(() => { vi.advanceTimersByTime(150); });
    expect(screen.queryByRole('status')).toBeNull();
  });
});

describe('Problem', () => {
  it('says what went wrong and offers Try again', () => {
    const retry = vi.fn();
    render(<Problem error="Could not read Money." onRetry={retry} />);
    expect(screen.getByRole('alert').textContent).toContain('Could not read Money.');
    act(() => { screen.getByRole('button', { name: 'Try again' }).click(); });
    expect(retry).toHaveBeenCalled();
  });

  it('a gap in the demo copy is a note, not an error', () => {
    render(<Problem error={DEMO_GAP} onRetry={() => {}} />);
    expect(screen.queryByRole('alert')).toBeNull();
    expect(screen.getByRole('status').textContent).toBe('The demo copy has no data for this.');
    expect(screen.queryByRole('button')).toBeNull();
  });
});
