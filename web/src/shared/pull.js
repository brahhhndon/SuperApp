import { useEffect, useRef, useState } from 'react';
import { pageLocked } from './scrollLock.js';

/**
 * Pull down from the top of the page to refresh — the gesture every phone
 * app has, and the one a thumb reaches for before it finds a button.
 *
 * Window-level touch listeners, passive, so scrolling is never slowed. A
 * pull only begins with the page scrolled to the top; it is damped by half
 * so the indicator moves less than the thumb; not while a sheet is open (see
 * scrollLock.js); and it fires once, on release,
 * past the threshold. Returns the pulled height (0 to the threshold) and
 * whether a release would refresh, for the indicator.
 */
export const PULL_THRESHOLD = 72;

export function usePullToRefresh(onRefresh, { threshold = PULL_THRESHOLD, enabled = true } = {}) {
  const [pull, setPull] = useState(0);
  const pulled = useRef(0);
  const start = useRef(null);

  useEffect(() => {
    if (!enabled) return undefined;
    const onStart = (e) => {
      const y = e.touches?.[0]?.clientY;
      // Not while a sheet is open over the page: a drag down inside it is its
      // own scroll or its own dismiss, and releasing past the threshold would
      // reload the page behind it.
      start.current = (globalThis.scrollY || 0) <= 0 && y != null && !pageLocked() ? y : null;
    };
    const onMove = (e) => {
      if (start.current == null) return;
      const d = (e.touches?.[0]?.clientY ?? start.current) - start.current;
      pulled.current = d > 0 ? Math.min(d * 0.5, threshold) : 0;
      setPull(pulled.current);
    };
    const onEnd = () => {
      if (start.current == null) return;
      const was = pulled.current;
      start.current = null;
      pulled.current = 0;
      setPull(0);
      if (was >= threshold) onRefresh();
    };
    const opts = { passive: true };
    globalThis.addEventListener('touchstart', onStart, opts);
    globalThis.addEventListener('touchmove', onMove, opts);
    globalThis.addEventListener('touchend', onEnd, opts);
    globalThis.addEventListener('touchcancel', onEnd, opts);
    return () => {
      globalThis.removeEventListener('touchstart', onStart, opts);
      globalThis.removeEventListener('touchmove', onMove, opts);
      globalThis.removeEventListener('touchend', onEnd, opts);
      globalThis.removeEventListener('touchcancel', onEnd, opts);
    };
  }, [onRefresh, threshold, enabled]);

  return { pull, ready: pull >= threshold };
}
