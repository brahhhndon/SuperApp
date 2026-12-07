import { afterEach, describe, expect, it, vi } from 'vitest';
import { EDGE_PX, THRESHOLD_PX, installEdgeBack } from './edgeBack.js';

/** The real document, as an installed app on a touch screen (or not). */
function appWindow({ standalone = true, touch = true } = {}) {
  return {
    document,
    navigator: { standalone },
    matchMedia: (q) => ({ matches: q === '(pointer: coarse)' ? touch : false }),
    getComputedStyle: (el) => window.getComputedStyle(el),
  };
}

const touch = (type, x, y, target = document.body) => {
  const point = { clientX: x, clientY: y, target };
  const event = new Event(type, { bubbles: true });
  Object.assign(event, { touches: type === 'touchend' ? [] : [point], changedTouches: [point] });
  target.dispatchEvent(event);
};

const swipe = (fromX, toX, y = 300, target) => {
  touch('touchstart', fromX, y, target);
  for (let x = fromX; x <= toX; x += 10) touch('touchmove', x, y, target);
  touch('touchmove', toX, y, target);
  touch('touchend', toX, y, target);
};

let uninstall;
afterEach(() => { uninstall?.(); document.body.innerHTML = ''; });

describe('swipe from the left edge to go back', () => {
  it('goes back once the finger has come far enough in from the edge', () => {
    const back = vi.fn();
    uninstall = installEdgeBack(back, appWindow());
    swipe(4, 4 + THRESHOLD_PX + 5);
    expect(back).toHaveBeenCalledTimes(1);
  });

  it('a short swipe shows the arrow and goes nowhere', () => {
    const back = vi.fn();
    uninstall = installEdgeBack(back, appWindow());
    touch('touchstart', 4, 300);
    touch('touchmove', 40, 300);
    expect(document.querySelector('.edge-back')).not.toBeNull();
    touch('touchend', 40, 300);
    expect(back).not.toHaveBeenCalled();
    expect(document.querySelector('.edge-back')).toBeNull();
  });

  it('only from the edge, and not a vertical scroll that starts there', () => {
    const back = vi.fn();
    uninstall = installEdgeBack(back, appWindow());
    swipe(EDGE_PX + 20, EDGE_PX + 20 + THRESHOLD_PX + 20);
    touch('touchstart', 4, 300);
    touch('touchmove', 6, 340);
    touch('touchmove', 120, 360);
    touch('touchend', 120, 360);
    expect(back).not.toHaveBeenCalled();
  });

  it('leaves a sheet and a field to their own gestures', () => {
    const back = vi.fn();
    document.body.innerHTML = '<div role="dialog"><p id="in">x</p></div><input id="f">';
    uninstall = installEdgeBack(back, appWindow());
    swipe(4, 140, 300, document.getElementById('in'));
    swipe(4, 140, 300, document.getElementById('f'));
    expect(back).not.toHaveBeenCalled();
  });

  it('does nothing in a Safari tab, which has its own, or with a mouse', () => {
    const back = vi.fn();
    uninstall = installEdgeBack(back, appWindow({ standalone: false }));
    swipe(4, 140);
    uninstall();
    uninstall = installEdgeBack(back, appWindow({ touch: false }));
    swipe(4, 140);
    expect(back).not.toHaveBeenCalled();
  });
});
