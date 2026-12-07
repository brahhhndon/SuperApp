import { useRef, useState } from 'react';
import { haptic } from './haptic.js';

/**
 * A tap that waits on the server shows it at once (the owner, Nov 8: "Often
 * I click a button and there's no visual recognition that anything has
 * changed"). `run(key, fn)` gives a light haptic inside the tap (haptic.js
 * needs the gesture), marks `key` busy, calls `fn` in the same tick (so a
 * Face ID call inside it is still part of the tap) and clears it when `fn`
 * settles. While one is busy another tap does nothing.
 *
 * `busy` is the key waiting, or ''. `props(key)` is what its button takes:
 * disabled while any tap waits, since a tap on another control would be
 * dropped (review Nov 20, L5: it looked live and did nothing), and
 * `aria-busy` on the one waiting (button.css). The button's own words say
 * what it is doing ("Saving…"): the app draws no spinners.
 *
 * The guard is a ref as well as state: two taps in one frame both saw
 * `busy` as '' in the render's closure, and both ran (review Nov 20).
 */
export function useBusy() {
  const [busy, setBusy] = useState('');
  const waiting = useRef(false);
  const run = async (key, fn) => {
    if (busy || waiting.current) return undefined;
    waiting.current = true;
    haptic();
    setBusy(key);
    try {
      return await fn();
    } finally {
      waiting.current = false;
      setBusy('');
    }
  };
  const props = (key) => ({ disabled: Boolean(busy), 'aria-busy': busy === key || undefined });
  return { busy, run, props };
}
