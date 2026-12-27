import { afterEach, describe, expect, it, vi } from 'vitest';
import { haptic } from './haptic.js';

afterEach(() => { document.body.innerHTML = ''; });

describe('a tap you can feel', () => {
  it('asks for a short vibration where there is one (Android)', () => {
    const vibrate = vi.fn();
    haptic({ document, navigator: { vibrate } });
    expect(vibrate).toHaveBeenCalledWith(10);
  });

  it('on an iPhone adds nothing to the page and leaves the focus where it was', () => {
    document.body.innerHTML = '<button type="button">Approve</button>';
    const button = document.querySelector('button');
    button.focus();
    haptic({ document, navigator: {}, matchMedia: () => ({ matches: true }) });
    expect(document.activeElement).toBe(button);
    expect(document.body.children).toHaveLength(1);
  });
});
