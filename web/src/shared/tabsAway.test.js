import { afterEach, describe, expect, it, vi } from 'vitest';
import { AWAY, SCROLLED, TALL, scrollToTop, watchTabsAway } from './tabsAway.js';

describe('tabsAway and data-scrolled', () => {
  afterEach(() => {
    document.documentElement.removeAttribute(AWAY);
    document.documentElement.removeAttribute(SCROLLED);
    document.documentElement.removeAttribute(TALL);
    vi.restoreAllMocks();
  });

  it('toggles data-scrolled after scrolling past 4px and clears on scrollToTop', () => {
    let scrollY = 0;
    const listeners = {};
    const frames = [];
    const flush = () => {
      while (frames.length) frames.shift()();
    };
    const win = {
      document,
      get scrollY() { return scrollY; },
      addEventListener: (ev, fn) => { listeners[ev] = fn; },
      removeEventListener: (ev) => { delete listeners[ev]; },
      requestAnimationFrame: (fn) => frames.push(fn),
      cancelAnimationFrame: () => { frames.length = 0; },
      getComputedStyle: () => ({ getPropertyValue: () => '60' }),
      matchMedia: () => ({ matches: false }),
      scrollTo: vi.fn(),
    };

    const stop = watchTabsAway(win);
    expect(document.documentElement.hasAttribute(SCROLLED)).toBe(false);

    scrollY = 20;
    listeners.scroll();
    flush();
    expect(document.documentElement.hasAttribute(SCROLLED)).toBe(true);

    scrollY = 2;
    listeners.scroll();
    flush();
    expect(document.documentElement.hasAttribute(SCROLLED)).toBe(false);

    scrollY = 40;
    listeners.scroll();
    flush();
    expect(document.documentElement.hasAttribute(SCROLLED)).toBe(true);

    scrollToTop(win);
    expect(document.documentElement.hasAttribute(SCROLLED)).toBe(false);
    expect(document.documentElement.hasAttribute(AWAY)).toBe(false);

    // Scrolling right back down re-applies data-scrolled cleanly (N2).
    scrollY = 30;
    listeners.scroll();
    flush();
    expect(document.documentElement.hasAttribute(SCROLLED)).toBe(true);
    stop();
  });

  it('does not tuck .section-tabs and marks data-tabs-tall when wrapped taller than 25% of viewport height', () => {
    let scrollY = 0;
    const listeners = {};
    const frames = [];
    const flush = () => {
      while (frames.length) frames.shift()();
    };
    const tabs = document.createElement('nav');
    tabs.className = 'section-tabs';
    let mockHeight = 56;
    tabs.getBoundingClientRect = () => ({ top: 40, height: mockHeight });
    document.body.append(tabs);

    const win = {
      document,
      innerHeight: 800,
      get scrollY() { return scrollY; },
      addEventListener: (ev, fn) => { listeners[ev] = fn; },
      removeEventListener: (ev) => { delete listeners[ev]; },
      requestAnimationFrame: (fn) => frames.push(fn),
      cancelAnimationFrame: () => { frames.length = 0; },
      getComputedStyle: () => ({ getPropertyValue: () => '60' }),
    };

    const stop = watchTabsAway(win);
    expect(document.documentElement.hasAttribute(TALL)).toBe(false);
    mockHeight = 260; // > 25% of 800px (wrapped multi-row tabs at 53px text size)
    scrollY = 40;
    listeners.scroll();
    flush();
    expect(document.documentElement.hasAttribute(AWAY)).toBe(false);
    expect(document.documentElement.hasAttribute(TALL)).toBe(true);

    mockHeight = 56; // single-row pinned height tucks cleanly
    scrollY = 100;
    listeners.scroll();
    flush();
    expect(document.documentElement.hasAttribute(TALL)).toBe(false);
    expect(document.documentElement.hasAttribute(AWAY)).toBe(true);

    stop();

    // Tall row at initial mount sets data-tabs-tall immediately before any scroll.
    mockHeight = 260;
    const stopTall = watchTabsAway(win);
    expect(document.documentElement.hasAttribute(TALL)).toBe(true);
    stopTall();
    tabs.remove();
  });
});
