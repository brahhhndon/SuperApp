import { afterEach, describe, expect, it, vi } from 'vitest';
import { haptic } from './haptic.js';

const win = (extra) => ({
  document, matchMedia: (q) => ({ matches: q === '(pointer: coarse)' }), navigator: {}, ...extra,
});

afterEach(() => { document.body.innerHTML = ''; });

describe('a tap you can feel', () => {
  it('asks for a short vibration where there is one (Android)', () => {
    const vibrate = vi.fn();
    haptic(win({ navigator: { vibrate } }));
    expect(vibrate).toHaveBeenCalledWith(10);
  });

  it('on an iPhone, toggles one hidden switch, the haptic iOS gives a page', () => {
    const clicks = vi.fn();
    document.addEventListener('click', clicks);
    haptic(win());
    haptic(win());
    const inputs = document.querySelectorAll('input[switch]');
    expect(inputs).toHaveLength(1);
    expect(inputs[0].closest('label').getAttribute('aria-hidden')).toBe('true');
    expect(inputs[0].tabIndex).toBe(-1);
    expect(clicks).toHaveBeenCalled();
    document.removeEventListener('click', clicks);
  });

  it('does nothing with a mouse', () => {
    haptic(win({ matchMedia: () => ({ matches: false }) }));
    expect(document.querySelector('input[switch]')).toBeNull();
  });
});
