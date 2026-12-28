import { useCallback, useEffect, useEffectEvent, useRef, useState } from "react";
import { sheetIsOpen } from "../../shared/useBackCloses.js";

const write = (how, state, hash) => {
  const { pathname, search } = window.location;
  try {
    window.history[how](state, "", pathname + search + hash);
  } catch { /* the screen still changes */ }
};

/**
 * What is open over a list or a calendar (a restaurant, a night), in the address and on one
 * history entry of its own, so Back and the iOS edge swipe close it and leave what is under it
 * where it was. Another one opened takes the same entry. A link or a reload opens it too, and
 * Back from a link goes where the person came from. The entry is marked `detail`, which the
 * shell's edge swipe reads.
 *
 * The screen changes at once and the address catches up (`catchUp`), one step at a time: a sheet
 * or a form over it takes its own entry out first, and stepping back takes a moment. Rewriting
 * the top entry there and then put the address on the form's, and closing the form brought the
 * one from before back (review, 2026-12-28).
 *
 * `read(hash)`: what an address opens, null for nothing, undefined for another screen's address.
 * `hashOf(id)`: the address of it, or of what is under it (null).
 * `onMoved(hash)`: the address changed otherwise, a link or an older entry.
 * `onBack(id)`: Back closed it.
 * `docked`: it is beside the calendar, not over it, so opening one adds no entry.
 */
export function useAddress({ docked = false, read, hashOf, onMoved, onBack }) {
  const [id, setId] = useState(() => read(window.location.hash) ?? null);
  // What the listeners read: an address change can come before React has drawn the last one.
  const now = useRef(id);
  const under = useRef(null);         // the address below the open one's
  const behind = useRef(false);       // the address does not say `now` yet
  const stepping = useRef(false);     // history.back() was called, and has not happened yet

  const set = useCallback((next) => {
    now.current = next;
    setId(next);
  }, []);

  const stepBack = () => {
    stepping.current = true;
    window.history.back();
  };

  /** The address says what is open. What is under it may have changed since its entry was made. */
  const tidy = useCallback((open) => {
    if (window.location.hash !== hashOf(open)) write("replaceState", window.history.state, hashOf(open));
  }, [hashOf]);

  const catchUp = () => {
    if (stepping.current) return;
    const { hash } = window.location;
    const { state } = window.history;
    const named = read(hash);
    const want = now.current;
    if (named === undefined || (docked && named === null)) {
      behind.current = false;
      return;
    }
    if (sheetIsOpen(state)) return;                       // until its entry is out
    if (named !== want && named !== null && (state?.sheet || (want === null && state?.detail))) {
      stepBack();                                         // a sheet's that is gone, or its own
      return;
    }
    behind.current = false;
    if (named === null && want !== null) {
      under.current = hash;
      const { sheet: _, ...rest } = state || {};          // one left from before a reload stays there
      write("pushState", { ...rest, detail: true }, hashOf(want));
    } else if (named !== null || hash === under.current) tidy(want);
    else onMoved?.(hash);
  };

  /** Open `next`, or close (null). */
  const show = (next) => {
    set(next);
    behind.current = true;
    catchUp();
  };

  /** The address changed: open what it says. */
  const look = useCallback(() => {
    const { hash } = window.location;
    const named = read(hash);
    if (named === undefined) return;
    behind.current = false;
    const was = now.current;
    if (docked && named === null) return;
    if (named !== null && named === was) {                // a sheet over it closed
      if (!sheetIsOpen(window.history.state)) tidy(named);
      return;
    }
    if (named !== was) set(named);
    if (named === null && was !== null && hash === under.current) tidy(null);
    else onMoved?.(hash);
    if (named === null && was !== null) onBack?.(was);
  }, [docked, read, set, tidy, onMoved, onBack]);

  const hear = useEffectEvent((event) => {
    if (event.type === "popstate") stepping.current = false;
    else if (stepping.current) return;                    // the step before's
    if (behind.current) catchUp();
    else look();
  });
  useEffect(() => {
    // The phone's Back makes a popstate; a link to another address, a hashchange as well.
    const follow = (event) => hear(event);
    window.addEventListener("popstate", follow);
    window.addEventListener("hashchange", follow);
    return () => {
      window.removeEventListener("popstate", follow);
      window.removeEventListener("hashchange", follow);
    };
  }, []);

  return { id, show, look };
}
