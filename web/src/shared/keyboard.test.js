import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { SETTLE_MS, installKeyboard, keyboardInset } from './keyboard.js';

function fakeWindow() {
  const listeners = {};
  const vv = {
    height: 800, offsetTop: 0,
    addEventListener: (type, fn) => { listeners[type] = fn; },
    removeEventListener: (type) => { delete listeners[type]; },
  };
  return { win: { innerHeight: 800, visualViewport: vv }, vv, fire: (type) => listeners[type]?.() };
}

let uninstall;
let input;
const root = document.documentElement;
const inset = () => root.style.getPropertyValue('--kb-inset');

beforeEach(() => {
  vi.useFakeTimers();
  document.body.innerHTML = '<input id="i" type="text"><button id="b">Go</button>';
  input = document.getElementById('i');
});

afterEach(() => {
  uninstall?.();
  vi.useRealTimers();
});

describe('the keyboard', () => {
  it('measures what the keyboard covers', () => {
    expect(keyboardInset({ innerHeight: 800, visualViewport: { height: 480, offsetTop: 0 } })).toBe(320);
    expect(keyboardInset({ innerHeight: 800, visualViewport: { height: 480, offsetTop: 20 } })).toBe(300);
    expect(keyboardInset({ innerHeight: 800 })).toBe(0);
  });

  it('publishes the inset and the open state while a field has focus', () => {
    const { win, vv, fire } = fakeWindow();
    uninstall = installKeyboard(win, document);
    expect(inset()).toBe('0px');
    input.focus();
    vv.height = 460;
    fire('resize');
    expect(inset()).toBe('340px');
    expect(root.hasAttribute('data-keyboard')).toBe(true);
  });

  it('ignores a viewport change with nothing to type in (a pinch, a toolbar)', () => {
    const { win, vv, fire } = fakeWindow();
    uninstall = installKeyboard(win, document);
    vv.height = 460;
    fire('resize');
    expect(root.hasAttribute('data-keyboard')).toBe(false);
  });

  it('resets after the keyboard closes even if the viewport stays offset (iOS 26–27)', () => {
    const { win, vv, fire } = fakeWindow();
    uninstall = installKeyboard(win, document);
    input.focus();
    vv.height = 460;
    fire('resize');
    input.blur();
    vv.height = 790; vv.offsetTop = 30; // the stuck offset
    vi.advanceTimersByTime(SETTLE_MS);
    expect(inset()).toBe('0px');
    expect(root.hasAttribute('data-keyboard')).toBe(false);
  });

  // An installed app on iOS 27: the keyboard opens and the visual viewport
  // does not change (iPhone simulator, Oct 29). On a touch screen a focused
  // field is the keyboard; with a mouse it is not.
  it('on a touch screen, a focused field is the keyboard even when the viewport never shrinks', () => {
    const { win } = fakeWindow();
    win.matchMedia = (q) => ({ matches: q === '(pointer: coarse)' });
    uninstall = installKeyboard(win, document);
    input.focus();
    expect(root.hasAttribute('data-keyboard')).toBe(true);
    expect(inset()).toBe('0px');
    input.blur();
    vi.advanceTimersByTime(SETTLE_MS);
    expect(root.hasAttribute('data-keyboard')).toBe(false);
  });

  it('a select or a date field opens a picker, not the keyboard', () => {
    const { win } = fakeWindow();
    win.matchMedia = (q) => ({ matches: q === '(pointer: coarse)' });
    document.body.innerHTML = '<select id="s"><option>a</option></select><input id="d" type="date">';
    uninstall = installKeyboard(win, document);
    document.getElementById('s').focus();
    expect(root.hasAttribute('data-keyboard')).toBe(false);
    document.getElementById('d').focus();
    expect(root.hasAttribute('data-keyboard')).toBe(false);
  });

  it('with a mouse, a focused field is not the keyboard', () => {
    const { win } = fakeWindow();
    win.matchMedia = () => ({ matches: false });
    uninstall = installKeyboard(win, document);
    input.focus();
    expect(root.hasAttribute('data-keyboard')).toBe(false);
  });

  it('does nothing where there is no visual viewport', () => {
    expect(() => installKeyboard({ innerHeight: 800 }, document)()).not.toThrow();
  });
});
