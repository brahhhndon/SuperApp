/**
 * The reveal behavior's arithmetic, which is the whole of it.
 *
 * Most of these are about *not* scrolling. Anything that moves the page under
 * someone is far more irritating when it fires at the wrong moment than it is
 * useful when it fires at the right one, so the cases that must do nothing are
 * worth more tests than the case that must act.
 */
import { describe, expect, it, vi } from 'vitest';
import { panelFor, scrollNeeded, watchDisclosures } from './reveal.js';

const rect = (top, bottom) => ({ top, bottom, height: bottom - top });

describe('deciding whether to scroll at all', () => {
  const VIEWPORT = 800;

  it('does nothing when the panel already fits', () => {
    expect(scrollNeeded(rect(100, 140), rect(140, 400), VIEWPORT)).toBe(0);
  });

  it('does nothing when it fits exactly, margin included', () => {
    expect(scrollNeeded(rect(100, 140), rect(140, VIEWPORT - 16), VIEWPORT)).toBe(0);
  });

  it('scrolls just enough to clear the bottom', () => {
    // 100px past the fold, plus the 16px margin.
    expect(scrollNeeded(rect(300, 340), rect(340, 900), VIEWPORT)).toBe(116);
  });

  it('never scrolls the trigger off the top', () => {
    // The panel wants 400px of scroll; the trigger is only 50px down, so
    // moving more than 50 would lose the control that was just pressed.
    expect(scrollNeeded(rect(50, 90), rect(90, 1200), VIEWPORT)).toBe(50);
  });

  it('refuses to move when the trigger is already at the top', () => {
    expect(scrollNeeded(rect(0, 40), rect(40, 2000), VIEWPORT)).toBe(0);
  });

  it('accounts for sticky chrome above the trigger', () => {
    // 56px of nav is covering the top, so only 44 of the trigger's 100px of
    // room is actually usable.
    expect(scrollNeeded(rect(100, 140), rect(140, 2000), VIEWPORT, 56)).toBe(44);
  });

  it('never returns a negative scroll', () => {
    // A panel above the fold must never scroll the page upward.
    expect(scrollNeeded(rect(400, 440), rect(-200, 100), VIEWPORT)).toBe(0);
  });
});

describe('finding what a trigger revealed', () => {
  it('prefers aria-controls', () => {
    document.body.innerHTML =
      '<button aria-controls="p" aria-expanded="true"></button><div id="x"></div><div id="p"></div>';
    const trigger = document.querySelector('button');
    expect(panelFor(trigger, document).id).toBe('p');
  });

  it('falls back to the next sibling', () => {
    // Most of these disclosures are a header followed by a body, with no id
    // anywhere — so the fallback is the common path, not the edge case.
    document.body.innerHTML = '<button aria-expanded="true"></button><div id="body"></div>';
    expect(panelFor(document.querySelector('button'), document).id).toBe('body');
  });

  it('returns null when there is nothing after it', () => {
    document.body.innerHTML = '<div><button aria-expanded="true"></button></div>';
    expect(panelFor(document.querySelector('button'), document)).toBeNull();
  });
});

describe('watching the document', () => {
  function harness({ panelBottom = 2000, triggerTop = 300 } = {}) {
    document.body.innerHTML =
      '<button aria-expanded="false"></button><div class="panel"></div>';
    const trigger = document.querySelector('button');
    const panel = document.querySelector('.panel');
    trigger.getBoundingClientRect = () => rect(triggerTop, triggerTop + 40);
    panel.getBoundingClientRect = () => rect(triggerTop + 40, panelBottom);
    const scrollBy = vi.fn();
    const win = {
      innerHeight: 800,
      scrollBy,
      getComputedStyle: () => ({ getPropertyValue: () => '0px' }),
      matchMedia: () => ({ matches: false }),
    };
    const stop = watchDisclosures({ doc: document, win, schedule: (fn) => fn() });
    return { trigger, scrollBy, stop };
  }

  const settle = () => new Promise((r) => setTimeout(r, 0));

  it('scrolls when a disclosure opens below the fold', async () => {
    const { trigger, scrollBy, stop } = harness();
    trigger.setAttribute('aria-expanded', 'true');
    await settle();
    expect(scrollBy).toHaveBeenCalledTimes(1);
    expect(scrollBy.mock.calls[0][0].top).toBeGreaterThan(0);
    stop();
  });

  it('does nothing when a disclosure closes', async () => {
    const { trigger, scrollBy, stop } = harness();
    trigger.setAttribute('aria-expanded', 'true');
    await settle();
    scrollBy.mockClear();
    trigger.setAttribute('aria-expanded', 'false');
    await settle();
    expect(scrollBy).not.toHaveBeenCalled();
    stop();
  });

  it('does nothing when the panel already fits', async () => {
    const { trigger, scrollBy, stop } = harness({ panelBottom: 500 });
    trigger.setAttribute('aria-expanded', 'true');
    await settle();
    expect(scrollBy).not.toHaveBeenCalled();
    stop();
  });

  it('ignores a repeated "true" that is not an opening', async () => {
    // React re-rendering an already-open disclosure must not re-scroll the
    // page out from under someone who is reading it.
    const { trigger, scrollBy, stop } = harness();
    trigger.setAttribute('aria-expanded', 'true');
    await settle();
    scrollBy.mockClear();
    trigger.setAttribute('aria-expanded', 'true');
    await settle();
    expect(scrollBy).not.toHaveBeenCalled();
    stop();
  });

  it('stops watching when torn down', async () => {
    const { trigger, scrollBy, stop } = harness();
    stop();
    trigger.setAttribute('aria-expanded', 'true');
    await settle();
    expect(scrollBy).not.toHaveBeenCalled();
  });
});
