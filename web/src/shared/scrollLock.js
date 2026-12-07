import { useEffect } from 'react';

/**
 * The page behind an open sheet does not scroll (Nov 10: "scrolling issues in
 * Settings and throughout Money whenever there are overlapping windows").
 *
 * Sheet is not modal (an Undo toast has to stay reachable), so Base UI never
 * locked the page: a drag that started on the backdrop, or that ran past the
 * end of the sheet's own scroller, moved the page underneath, and a drag
 * down inside a sheet scrolled to its top began a pull-to-refresh of the page
 * behind it. Both are one thing: while anything is open over the page, the
 * page is not scrollable and not pullable.
 *
 * A count, not a flag: a second sheet opening over the first (or one
 * replacing another in the same frame) must not unlock the page when the
 * first closes. The last one to close gives the page back exactly as it was,
 * scroll position included, since `overflow: hidden` on the root moves
 * nothing.
 */
let held = 0;
let before = null;

const root = () => globalThis.document?.documentElement;

function apply() {
  const html = root();
  if (!html) return;
  before = { overflow: html.style.overflow, overscroll: html.style.overscrollBehavior, gutter: html.style.paddingRight };
  // A desktop scrollbar that goes away would widen the page by its width:
  // hold that width as padding while the page is locked.
  const gutter = Math.max(0, (globalThis.innerWidth || 0) - html.clientWidth);
  html.style.overflow = 'hidden';
  html.style.overscrollBehavior = 'none';
  if (gutter > 0) html.style.paddingRight = `${gutter}px`;
  html.dataset.scrollLocked = '';
}

function release() {
  const html = root();
  if (!html || !before) return;
  html.style.overflow = before.overflow;
  html.style.overscrollBehavior = before.overscroll;
  html.style.paddingRight = before.gutter;
  delete html.dataset.scrollLocked;
  before = null;
}

/** Lock the page; returns the one function that gives this lock back. */
export function lockPageScroll() {
  held += 1;
  if (held === 1) apply();
  let given = false;
  return () => {
    if (given) return;
    given = true;
    held -= 1;
    if (held === 0) release();
  };
}

/** Whether something is open over the page now. */
export const pageLocked = () => held > 0;

/** Lock the page while `open`. */
export function useScrollLock(open) {
  useEffect(() => (open ? lockPageScroll() : undefined), [open]);
}
