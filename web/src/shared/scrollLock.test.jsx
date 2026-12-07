/**
 * The page behind an open sheet does not scroll or pull (scrollLock.js).
 * Nov 10: a drag on the backdrop moved the page under a purchase, and a drag
 * down inside a sheet at the page's top began a pull-to-refresh behind it.
 */
import { act, fireEvent, render } from '@testing-library/react';
import { useState } from 'react';
import { describe, expect, it, vi } from 'vitest';
import PullToRefresh from './PullToRefresh.jsx';
import Sheet from './Sheet.jsx';
import { lockPageScroll, pageLocked } from './scrollLock.js';
import { PULL_THRESHOLD } from './pull.js';

const html = document.documentElement;

describe('lockPageScroll', () => {
  it('holds the page while any lock is out, and gives it back with the last', () => {
    html.style.overflow = 'auto';
    const first = lockPageScroll();
    expect(html.style.overflow).toBe('hidden');
    expect(pageLocked()).toBe(true);
    const second = lockPageScroll();
    first();
    // The first sheet closing under a second does not unlock the page.
    expect(html.style.overflow).toBe('hidden');
    expect(pageLocked()).toBe(true);
    second();
    expect(html.style.overflow).toBe('auto');
    expect(pageLocked()).toBe(false);
    expect(html.dataset.scrollLocked).toBeUndefined();
    html.style.overflow = '';
  });

  it('gives a lock back once, however often it is asked', () => {
    const a = lockPageScroll();
    const b = lockPageScroll();
    a(); a(); a();
    expect(pageLocked()).toBe(true);
    b();
    expect(pageLocked()).toBe(false);
  });
});

function Two() {
  const [a, setA] = useState(true);
  const [b, setB] = useState(true);
  return (
    <>
      <button type="button" onClick={() => setA(false)}>Drop one</button>
      <button type="button" onClick={() => setB(false)}>Drop two</button>
      <Sheet open={a} onClose={() => setA(false)} title="One" titleId="one" dismissible={false}><p>one</p></Sheet>
      <Sheet open={b} onClose={() => setB(false)} title="Two" titleId="two" dismissible={false}><p>two</p></Sheet>
    </>
  );
}

describe('a sheet', () => {
  it('locks the page while open, and stays locked until the last of two stacked sheets closes', async () => {
    const { findByRole, getByRole, unmount } = render(<Two />);
    await findByRole('dialog', { name: 'One' });
    expect(pageLocked()).toBe(true);
    act(() => { fireEvent.click(getByRole('button', { name: 'Drop one' })); });
    expect(pageLocked()).toBe(true);
    act(() => { fireEvent.click(getByRole('button', { name: 'Drop two' })); });
    expect(pageLocked()).toBe(false);
    unmount();
  });

  it('gives the page back when it is removed while open', async () => {
    const { findByRole, unmount } = render(<Two />);
    await findByRole('dialog', { name: 'One' });
    expect(pageLocked()).toBe(true);
    unmount();
    expect(pageLocked()).toBe(false);
    expect(html.style.overflow).toBe('');
  });
});

describe('pull to refresh with a sheet open', () => {
  it('does not begin, so releasing inside a sheet cannot reload the page behind it', () => {
    const onRefresh = vi.fn();
    render(<PullToRefresh onRefresh={onRefresh} />);
    const touch = (type, y) => fireEvent[type](window, { touches: type === 'touchEnd' ? [] : [{ clientY: y }] });
    const unlock = lockPageScroll();
    act(() => { touch('touchStart', 100); touch('touchMove', 100 + PULL_THRESHOLD * 2 + 10); touch('touchEnd'); });
    expect(onRefresh).not.toHaveBeenCalled();
    unlock();
    act(() => { touch('touchStart', 100); touch('touchMove', 100 + PULL_THRESHOLD * 2 + 10); touch('touchEnd'); });
    expect(onRefresh).toHaveBeenCalledTimes(1);
  });
});
