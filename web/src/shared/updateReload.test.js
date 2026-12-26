/**
 * A section whose code is gone after a deploy: reload once for the new build,
 * never in a loop.
 */
import { act, renderHook } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { CHECK_EVERY_MS, RELOADED_KEY, __testing, installUpdateReload, shouldReload, useUpdateReady, watchForUpdate } from './updateReload.js';

const memory = () => {
  const m = new Map();
  return { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)) };
};

function fakeWindow() {
  const listeners = {};
  return {
    sessionStorage: memory(),
    location: { reload: vi.fn() },
    addEventListener: (name, fn) => { listeners[name] = fn; },
    fire(name) {
      const event = { defaultPrevented: false, preventDefault() { this.defaultPrevented = true; } };
      listeners[name]?.(event);
      return event;
    },
  };
}

describe('a missing code file after a deploy', () => {
  it('reloads for the new build, and keeps the error from reaching the screen', () => {
    const win = fakeWindow();
    installUpdateReload(win);
    const event = win.fire('vite:preloadError');
    expect(win.location.reload).toHaveBeenCalledTimes(1);
    expect(event.defaultPrevented).toBe(true);
  });

  it('reloads once: a second failure right after goes to the screen’s card', () => {
    const win = fakeWindow();
    installUpdateReload(win);
    win.fire('vite:preloadError');
    const second = win.fire('vite:preloadError');
    expect(win.location.reload).toHaveBeenCalledTimes(1);
    expect(second.defaultPrevented).toBe(false);
  });

  it('never while the page is being left: that would cut off the navigation', () => {
    for (const leaving of ['pagehide', 'beforeunload']) {
      const win = fakeWindow();
      installUpdateReload(win);
      win.fire(leaving);
      const event = win.fire('vite:preloadError');
      expect(win.location.reload).not.toHaveBeenCalled();
      expect(event.defaultPrevented).toBe(false);
    }
  });

  it('may reload again after a minute, for the next deploy', () => {
    const storage = memory();
    expect(shouldReload(storage, 1000)).toBe(true);
    expect(shouldReload(storage, 30_000)).toBe(false);
    expect(shouldReload(storage, 62_000)).toBe(true);
    expect(storage.getItem(RELOADED_KEY)).toBe('62000');
  });

  it('without storage, it never reloads (it couldn’t tell a loop)', () => {
    expect(shouldReload(undefined)).toBe(false);
    expect(shouldReload({ getItem() { throw new Error('blocked'); } })).toBe(false);
  });
});

describe('an update that waits for you (review, Dec 24 2026)', () => {
  afterEach(() => { __testing.reset(); document.body.innerHTML = ''; document.head.innerHTML = ''; });

  it('never reloads over an open sheet or a field being typed in: the banner offers it', () => {
    for (const html of ['<div role="dialog"></div>', '<textarea></textarea>']) {
      __testing.reset();
      document.body.innerHTML = html;
      document.querySelector('textarea')?.focus();
      const { result, unmount } = renderHook(() => useUpdateReady());
      expect(result.current).toBe(false);
      const win = { ...fakeWindow(), document };
      installUpdateReload(win);
      act(() => { win.fire('vite:preloadError'); });
      expect(win.location.reload).not.toHaveBeenCalled();
      expect(result.current).toBe(true);
      unmount();
    }
  });

  it('asks for the newest build on coming back, at most every ten minutes, and offers a different one', async () => {
    document.head.innerHTML = '<meta name="superapp-assets" content="/assets/index-a.js">';
    let at = 0;
    let theirs = '/assets/index-a.js';
    const ask = vi.fn(async () => ({ ok: true, redirected: false, text: async () => `<meta name="superapp-assets" content="${theirs}">` }));
    const stop = watchForUpdate({ ask, now: () => at });
    const { result, unmount } = renderHook(() => useUpdateReady());
    const back = async () => { await act(async () => { document.dispatchEvent(new Event('visibilitychange')); }); };
    await back();
    expect(ask).not.toHaveBeenCalled();
    at += CHECK_EVERY_MS;
    await back();
    expect(result.current).toBe(false);
    theirs = '/assets/index-b.js';
    await back();
    expect(ask).toHaveBeenCalledTimes(1);
    at += CHECK_EVERY_MS;
    await back();
    expect(result.current).toBe(true);
    stop(); unmount();
  });
});
