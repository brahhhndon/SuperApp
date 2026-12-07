/**
 * A section whose code is gone after a deploy: reload once for the new build,
 * never in a loop.
 */
import { describe, expect, it, vi } from 'vitest';
import { RELOADED_KEY, installUpdateReload, shouldReload } from './updateReload.js';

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
