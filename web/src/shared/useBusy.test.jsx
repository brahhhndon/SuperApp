/**
 * useBusy (review Nov 20 2026): two taps in one frame run once, and while one tap waits every
 * control it backs is disabled, so a tap elsewhere isn't silently dropped (L5).
 */
import { act, fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { useBusy } from './useBusy.js';

function Two({ fn }) {
  const { busy, run, props } = useBusy();
  return (
    <>
      <button type="button" {...props('a')} onClick={() => run('a', fn)}>{busy === 'a' ? 'Saving…' : 'A'}</button>
      <button type="button" {...props('b')} onClick={() => run('b', fn)}>B</button>
    </>
  );
}

describe('useBusy', () => {
  it('runs once for two taps before React draws again', async () => {
    let done;
    const fn = vi.fn(() => new Promise((ok) => { done = ok; }));
    render(<Two fn={fn} />);
    const a = screen.getByRole('button', { name: 'A' });
    act(() => { a.click(); a.click(); });
    expect(fn).toHaveBeenCalledTimes(1);
    await act(async () => { done(); });
  });

  it('disables the other controls while one waits, and marks only that one busy', async () => {
    let done;
    render(<Two fn={() => new Promise((ok) => { done = ok; })} />);
    fireEvent.click(screen.getByRole('button', { name: 'A' }));
    const b = screen.getByRole('button', { name: 'B' });
    expect(b.disabled).toBe(true);
    expect(b.getAttribute('aria-busy')).toBeNull();
    expect(screen.getByRole('button', { name: 'Saving…' }).getAttribute('aria-busy')).toBe('true');
    await act(async () => { done(); });
    expect(b.disabled).toBe(false);
  });
});
