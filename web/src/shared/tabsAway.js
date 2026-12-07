import { useEffect } from 'react';

/**
 * A section's tab row tucks behind the app's bar while the page scrolls down,
 * and comes back on any scroll up, the way Safari's own bar does (the owner,
 * Nov 24: the tabs sat only at the top of each page, so moving between a
 * section's tabs meant scrolling all the way back first).
 *
 * The state is one attribute on the root, `data-tabs-away`, which shell.css
 * reads below --large; the sidebar carries the tabs from there. It is set only
 * while the row is pinned under the bar: hiding a row still in the page's flow
 * would pull it up over what is above it.
 *
 * `step` is how far the page must travel one way before the row changes, so a
 * thumb resting on the glass does not flicker it.
 */
export const AWAY = 'data-tabs-away';
export const SCROLLED = 'data-scrolled';
export const TALL = 'data-tabs-tall';
const STEP = 12;
const SCROLLED_Y = 4;

/** The next state, from the last one and where the page and the row are. Pure, for tests. */
export function nextAway({ away, travel, y, pinned }) {
  if (y <= 0 || !pinned) return false;
  if (travel >= STEP) return true;
  if (travel <= -STEP) return false;
  return away;
}

export function watchTabsAway(win = globalThis.window) {
  const doc = win?.document;
  if (!doc) return () => {};
  const root = doc.documentElement;
  let last = Math.max(0, win.scrollY || 0);
  let travel = 0;
  let away = root.hasAttribute(AWAY);
  let tall = root.hasAttribute(TALL);
  let scrolled = last > SCROLLED_Y;
  if (scrolled) root.setAttribute(SCROLLED, '');
  else root.removeAttribute(SCROLLED);
  let frame = 0;

  const inspectRow = () => {
    const row = doc.querySelector('.section-tabs');
    if (!row) return { pinned: false, tall: false };
    const bar = parseFloat(win.getComputedStyle(root).getPropertyValue('--shell-bar-h')) || 0;
    const rect = row.getBoundingClientRect();
    // Keep tall wrapped tab rows (such as 53px accessibility text size) static and visible
    // instead of pinning over the page or tucking away.
    const maxRowH = win.innerHeight ? win.innerHeight * 0.25 : Infinity;
    if (rect.height > maxRowH) return { pinned: false, tall: true };
    return { pinned: rect.top <= bar + 1, tall: false };
  };

  const syncTall = (rowState) => {
    tall = root.hasAttribute(TALL);
    if (rowState.tall !== tall) {
      tall = rowState.tall;
      if (tall) root.setAttribute(TALL, '');
      else root.removeAttribute(TALL);
    }
  };

  const update = () => {
    frame = 0;
    const y = Math.max(0, win.scrollY || 0);
    // Re-sync with any external attribute clear (e.g. scrollToTop or route change).
    scrolled = root.hasAttribute(SCROLLED);
    away = root.hasAttribute(AWAY);
    const nextScrolled = y > SCROLLED_Y;
    if (nextScrolled !== scrolled) {
      scrolled = nextScrolled;
      if (scrolled) root.setAttribute(SCROLLED, '');
      else root.removeAttribute(SCROLLED);
    }
    const moved = y - last;
    last = y;
    // A change of direction starts the count again.
    travel = Math.sign(moved) === Math.sign(travel) ? travel + moved : moved;
    const rowState = inspectRow();
    syncTall(rowState);
    const next = nextAway({ away, travel, y, pinned: rowState.pinned });
    if (next !== away) {
      away = next;
      travel = 0;
      if (away) root.setAttribute(AWAY, '');
      else root.removeAttribute(AWAY);
    }
  };
  const onScroll = () => {
    if (!frame) frame = win.requestAnimationFrame(update);
  };

  // Sync tall-tab state right on mount before any scroll event fires.
  syncTall(inspectRow());
  win.addEventListener('scroll', onScroll, { passive: true });
  win.addEventListener?.('resize', onScroll, { passive: true });
  return () => {
    win.removeEventListener('scroll', onScroll);
    win.removeEventListener?.('resize', onScroll);
    if (frame) win.cancelAnimationFrame(frame);
    root.removeAttribute(AWAY);
    root.removeAttribute(SCROLLED);
    root.removeAttribute(TALL);
  };
}

/** Shell's: watch while the app is open, and show the row again on every new page. */
export function useTabsAway(pathname) {
  useEffect(() => watchTabsAway(), []);
  useEffect(() => {
    const win = globalThis.window;
    const root = globalThis.document?.documentElement;
    if (!root) return undefined;
    root.removeAttribute(AWAY);
    if ((win?.scrollY || 0) <= SCROLLED_Y) root.removeAttribute(SCROLLED);
    const sync = () => {
      const row = globalThis.document?.querySelector('.section-tabs');
      const maxRowH = win?.innerHeight ? win.innerHeight * 0.25 : Infinity;
      const isTall = Boolean(row && row.getBoundingClientRect().height > maxRowH);
      if (isTall) root.setAttribute(TALL, '');
      else root.removeAttribute(TALL);
    };
    sync();
    const row = globalThis.document?.querySelector('.section-tabs');
    if (typeof globalThis.ResizeObserver === 'function' && row) {
      const ro = new globalThis.ResizeObserver(sync);
      ro.observe(row);
      return () => ro.disconnect();
    }
    return undefined;
  }, [pathname]);
}

/** Back to the top of the page, with the row shown: the bottom bar's tab tapped again. */
export function scrollToTop(win = globalThis.window) {
  if (!win) return;
  const still = win.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches;
  win.document?.documentElement.removeAttribute(AWAY);
  win.document?.documentElement.removeAttribute(SCROLLED);
  win.scrollTo?.({ top: 0, behavior: still ? 'auto' : 'smooth' });
}
