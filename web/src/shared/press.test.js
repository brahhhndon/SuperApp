import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { MIN_MS, installPress } from './press.js';

let uninstall;
let clock;
let button;

const fire = (type, target, init = {}) => {
  const event = new Event(type, { bubbles: true, cancelable: true });
  Object.assign(event, { button: 0, clientX: 10, clientY: 10, ...init });
  target.dispatchEvent(event);
};

beforeEach(() => {
  vi.useFakeTimers();
  clock = 0;
  document.body.innerHTML = '<button id="b"><span id="inner">Go</span></button><button id="off" disabled>No</button><p id="text">Words</p>';
  button = document.getElementById('b');
  uninstall = installPress(document, () => clock);
});

afterEach(() => {
  uninstall();
  vi.useRealTimers();
});

describe('the pressed state', () => {
  it('marks the control under the finger, even from a child', () => {
    fire('pointerdown', document.getElementById('inner'));
    expect(button.hasAttribute('data-pressed')).toBe(true);
  });

  it('holds a quick tap long enough to be seen, then lets go', () => {
    fire('pointerdown', button);
    clock = 20;
    fire('pointerup', button);
    expect(button.hasAttribute('data-pressed')).toBe(true);
    vi.advanceTimersByTime(MIN_MS);
    expect(button.hasAttribute('data-pressed')).toBe(false);
  });

  it('lets go at once after a long press', () => {
    fire('pointerdown', button);
    clock = MIN_MS + 50;
    fire('pointerup', button);
    expect(button.hasAttribute('data-pressed')).toBe(false);
  });

  it('cancels when the finger moves to scroll', () => {
    fire('pointerdown', button);
    fire('pointermove', button, { clientY: 30 });
    expect(button.hasAttribute('data-pressed')).toBe(false);
  });

  it('tolerates a few pixels of jitter', () => {
    fire('pointerdown', button);
    fire('pointermove', button, { clientX: 13, clientY: 14 });
    expect(button.hasAttribute('data-pressed')).toBe(true);
  });

  it('cancels when the page scrolls', () => {
    fire('pointerdown', button);
    fire('scroll', document);
    expect(button.hasAttribute('data-pressed')).toBe(false);
  });

  it('never presses a disabled control or plain text', () => {
    fire('pointerdown', document.getElementById('off'));
    expect(document.getElementById('off').hasAttribute('data-pressed')).toBe(false);
    fire('pointerdown', document.getElementById('text'));
    expect(document.querySelectorAll('[data-pressed]')).toHaveLength(0);
  });

  it('ignores a right click', () => {
    fire('pointerdown', button, { button: 2 });
    expect(button.hasAttribute('data-pressed')).toBe(false);
  });

  it('installs once per document', () => {
    const second = installPress(document, () => clock);
    fire('pointerdown', button);
    clock = 500;
    fire('pointerup', button);
    expect(button.hasAttribute('data-pressed')).toBe(false);
    second();
  });
});
