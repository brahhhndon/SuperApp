import { useEffect, useRef } from 'react';

/**
 * While a sheet is open it has its own entry in the browser's history, so
 * the phone's Back — the iOS edge-swipe, Android's button, the browser's —
 * closes the sheet instead of leaving the page (.claude/rules/components.md:
 * "Every sheet and pushed detail adds a history entry"). Before this, a
 * swipe back from a place on the trip left the trip.
 *
 * Closed by the app instead (its Close button, Escape, a tap outside), the
 * entry is taken back out, so Back afterwards goes where it would have.
 * Content changing while the sheet stays open (one place to another) is the
 * same entry: sheets never stack.
 *
 * The entry keeps the current URL and React Router's own state, so the
 * router sees no navigation either way. The take-back waits a tick: React's
 * StrictMode runs an effect, cleans it up and runs it again, and an entry
 * removed and pushed in the same moment would be removed after the push.
 *
 * `onClose('back', { cancel })`: a sheet that keeps itself open on a Back calls `cancel()`, and
 * its entry is back, so the next Back closes it again.
 */
export function useBackCloses(open, onClose) {
  const close = useRef(onClose);
  const isOpen = useRef(open);
  const mine = useRef(null);

  useEffect(() => { close.current = onClose; }, [onClose]);

  useEffect(() => {
    isOpen.current = open;
    return () => { isOpen.current = false; };
  }, [open]);

  useEffect(() => {
    const history = globalThis.history;
    if (!open || !history) return undefined;
    const push = () => {
      mine.current = `sheet-${Math.random().toString(36).slice(2, 10)}`;
      try {
        history.pushState({ ...(history.state || {}), sheet: mine.current }, '');
      } catch { /* a page that cannot push still closes by its own button */ }
    };
    if (!mine.current) push();
    // A sheet that declines a Back ("Discard changes?", then Keep editing) calls `cancel`, the
    // second argument: its entry is pushed again. Before, the entry was spent, so the next Back
    // left the page with the sheet open and its unsaved change dropped (review Nov 20, L2).
    const cancel = () => { if (isOpen.current && !mine.current) push(); };
    const onPop = () => {
      const marker = mine.current;
      if (!marker || history.state?.sheet === marker) return;
      mine.current = null;
      close.current?.('back', { cancel });
    };
    globalThis.addEventListener('popstate', onPop);
    return () => {
      globalThis.removeEventListener('popstate', onPop);
      const marker = mine.current;
      setTimeout(() => {
        if (!marker || mine.current !== marker || isOpen.current) return;
        mine.current = null;
        if (history.state?.sheet === marker) history.back();
      }, 0);
    };
  }, [open]);
}
