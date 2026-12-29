import { useCallback, useEffect, useEffectEvent, useRef, useState } from 'react';

/**
 * A reread that waits for work in hand (web review, Dec 28 2026). Money's tabs read again by
 * being built again, which closes an open sheet and drops what was typed in it. Asked for by the
 * person, that is fine; coming back online is nobody's tap, so it waits until no sheet is open
 * and nothing typed is still on the page.
 *
 * Returns `ask`, which rereads now or once the page is free, and `onTyped`, for the
 * onChangeCapture of what holds the tabs (React hands it changes in their sheets too).
 */
const EVERY_MS = 1000;
const SHEETS = '[role="dialog"], [role="alertdialog"]';
// Words and amounts. Not a search (it only filters), a date or a switch: those apply as they are set.
const WORDS = 'textarea, input:not([type]), input[type="text"], input[type="number"]';
// Where any choice is part of something not saved yet: a form, and the purchase beside the list.
const DRAFTS = 'form, .money-tx-inspector';

const inHand = (el) => el?.isConnected && (el.closest(DRAFTS) || (el.matches(WORDS) && el.value !== ''));

export function useHeldReread(reread) {
  const typed = useRef(new Set());
  const [held, setHeld] = useState(false);
  const free = useCallback(() => {
    for (const el of typed.current) if (!inHand(el)) typed.current.delete(el);
    return typed.current.size === 0 && !document.querySelector(SHEETS);
  }, []);
  const tryNow = useEffectEvent(() => {
    if (!free()) return;
    setHeld(false);
    reread();
  });
  useEffect(() => {
    if (!held) return undefined;
    const timer = setInterval(() => tryNow(), EVERY_MS);
    return () => clearInterval(timer);
  }, [held]);
  const ask = () => { if (free()) reread(); else setHeld(true); };
  const onTyped = useCallback((e) => { if (e.target?.matches && !e.target.matches('[type="search"]')) typed.current.add(e.target); }, []);
  return { ask, onTyped };
}
