import { useEffect, useRef } from 'react';


// The entries of what is open now.
const live = new Set();

/** Whether the entry with this state is a sheet's that is open now, not one it left behind. */
export const sheetIsOpen = (state) => Boolean(state?.sheet && live.has(state.sheet));

/**
 * Back over an entry whose sheet is gone goes one more. A link followed from inside a sheet goes
 * on top of the sheet's entry, which can then no longer be taken out: Back came to it later, the
 * same page again, and seemed to do nothing (Dec 24). Going Forward stops on it, or what lies
 * past it could not be reached. The shell's, with the router's location and navigation type.
 *
 * A page reloaded with a sheet over a pushed detail (`detail` in the state: the detail's own entry
 * is under the sheet's) goes back to the detail's, or its first Back would do nothing.
 */
export function useSkipClosedSheets(location, navigationType) {
  const at = useRef(null);
  useEffect(() => {
    const state = globalThis.history?.state;
    const from = at.current;
    at.current = state?.idx ?? 0;
    const left = state?.sheet && !live.has(state.sheet);
    const reloaded = from === null && state?.detail;
    if (left && (reloaded || (navigationType === 'POP' && from > at.current))) globalThis.history.back();
  }, [location, navigationType]);
}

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
      live.add(mine.current);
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
      live.delete(marker);
      mine.current = null;
      close.current?.('back', { cancel });
    };
    globalThis.addEventListener('popstate', onPop);
    return () => {
      globalThis.removeEventListener('popstate', onPop);
      const marker = mine.current;
      setTimeout(() => {
        if (!marker || mine.current !== marker || isOpen.current) return;
        live.delete(marker);
        mine.current = null;
        if (history.state?.sheet === marker) history.back();
      }, 0);
    };
  }, [open]);
}
