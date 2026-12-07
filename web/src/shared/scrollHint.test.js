/**
 * Rows that scroll sideways say so (2026-10-25: Recipe Box's chip
 * row gave no sign it scrolled).
 */
import { afterEach, describe, expect, it } from 'vitest';
import { edges, measure, watchScrollHints } from './scrollHint.js';

describe('which sides have more', () => {
  it('at the start: only after; in the middle: both; at the end: only before', () => {
    expect(edges({ scrollLeft: 0, clientWidth: 300, scrollWidth: 600 })).toEqual({ before: false, after: true });
    expect(edges({ scrollLeft: 150, clientWidth: 300, scrollWidth: 600 })).toEqual({ before: true, after: true });
    expect(edges({ scrollLeft: 300, clientWidth: 300, scrollWidth: 600 })).toEqual({ before: true, after: false });
  });

  it('a row that fits says nothing, and a pixel of rounding is not "more"', () => {
    expect(edges({ scrollLeft: 0, clientWidth: 300, scrollWidth: 300 })).toEqual({ before: false, after: false });
    expect(edges({ scrollLeft: 0.6, clientWidth: 300, scrollWidth: 300.8 })).toEqual({ before: false, after: false });
  });
});

describe('the watcher', () => {
  let stop = () => {};
  afterEach(() => { stop(); document.body.innerHTML = ''; });

  function row(scrollWidth) {
    const el = document.createElement('div');
    el.setAttribute('data-scroll-hint', '');
    Object.defineProperty(el, 'clientWidth', { value: 300, configurable: true });
    Object.defineProperty(el, 'scrollWidth', { value: scrollWidth, configurable: true });
    return el;
  }

  it('marks a row that is already there, and follows it as it scrolls', () => {
    const el = row(900);
    document.body.append(el);
    stop = watchScrollHints(document);
    expect(el.classList.contains('has-after')).toBe(true);
    expect(el.classList.contains('has-before')).toBe(false);
    el.scrollLeft = 600;
    el.dispatchEvent(new Event('scroll'));
    expect(el.classList.contains('has-before')).toBe(true);
    expect(el.classList.contains('has-after')).toBe(false);
  });

  it('finds a row that mounts later', async () => {
    stop = watchScrollHints(document);
    const el = row(900);
    document.body.append(el);
    await new Promise((r) => { setTimeout(r, 50); });
    expect(el.classList.contains('has-after')).toBe(true);
  });

  it('measures again when the row\'s chips arrive after it', async () => {
    // NYC Today's "Where": one placeholder chip while the boroughs load, so
    // the row fits; then the chips, and the same row is now too wide.
    const el = row(300);
    el.append(document.createElement('span'));
    document.body.append(el);
    stop = watchScrollHints(document);
    expect(el.classList.contains('has-after')).toBe(false);
    Object.defineProperty(el, 'scrollWidth', { value: 900, configurable: true });
    el.replaceChildren(...['Midtown', 'Chelsea', 'SoHo'].map((name) => {
      const chip = document.createElement('button');
      chip.textContent = name;
      return chip;
    }));
    await new Promise((r) => { setTimeout(r, 50); });
    expect(el.classList.contains('has-after')).toBe(true);
  });

  it('a chip that changes size re-measures its row, not itself', () => {
    let report;
    const original = globalThis.ResizeObserver;
    globalThis.ResizeObserver = class {
      constructor(cb) { report = cb; }
      observe() {}
      unobserve() {}
      disconnect() {}
    };
    try {
      const el = row(300);
      const chip = document.createElement('button');
      el.append(chip);
      document.body.append(el);
      stop = watchScrollHints(document);
      Object.defineProperty(el, 'scrollWidth', { value: 900, configurable: true });
      report([{ target: chip }]);
      expect(el.classList.contains('has-after')).toBe(true);
      expect(chip.className).toBe('');
    } finally {
      globalThis.ResizeObserver = original;
    }
  });

  it('lets go of a chip that has left its row', async () => {
    const observed = new Set();
    const original = globalThis.ResizeObserver;
    globalThis.ResizeObserver = class {
      observe(el) { observed.add(el); }
      unobserve(el) { observed.delete(el); }
      disconnect() { observed.clear(); }
    };
    try {
      const el = row(300);
      const placeholder = document.createElement('span');
      el.append(placeholder);
      document.body.append(el);
      stop = watchScrollHints(document);
      expect(observed.has(placeholder)).toBe(true);
      const chip = document.createElement('button');
      el.replaceChildren(chip);
      await new Promise((r) => { setTimeout(r, 50); });
      expect(observed.has(placeholder)).toBe(false);
      expect(observed.has(chip)).toBe(true);
    } finally {
      globalThis.ResizeObserver = original;
    }
  });

  it('leaves a row that fits alone', () => {
    const el = row(300);
    measure(el);
    expect(el.className).toBe('');
  });
});
