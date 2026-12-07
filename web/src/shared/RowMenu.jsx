import { Suspense, lazy, useEffect, useRef, useState } from 'react';
import './rowmenu.css';

/**
 * A row's own menu (roadmap X2): hold a row about half a second, right-click
 * it, or press the context-menu key (or Shift+F10) on it, and a small menu
 * of what can be done to it opens beside it. Money's purchases, recurring
 * payments and shops use it; any list can.
 *
 * A shortcut only, never the only way (CLAUDE.md rule 6, P6): every item is
 * a button somewhere else too, on the row or in the sheet the row opens.
 *
 *   - The hold is a timer that a move past a few pixels, a scroll (the
 *     browser's pointercancel) or lifting the finger cancels, so a list still
 *     scrolls under a thumb and a swipe on the row (SwipeRow) is still a swipe.
 *     A hold that opened the menu swallows the tap that follows it.
 *   - `.row-press` on the held element stops iOS's link preview and text
 *     selection there, and only there (mobile_pwa_patterns:
 *     `-webkit-touch-callout: none`).
 *   - Escape, a tap outside or an item closes it, and focus goes back to the
 *     row it came from (or the control in that row that had it).
 *   - The menu itself is Base UI's (arrow keys, Home and End, typing a
 *     letter), placed beside the row and flipped at the screen's edge; it
 *     loads on the first press, as Home's tile menu does, so no screen pays
 *     for it up front.
 *
 *   const menu = useRowMenu();
 *   <button className={PRESS_CLASS} {...menu.bind(tx)}>…</button>
 *   <RowMenu menu={menu} label={`${name}: actions`} items={menu.subject ? itemsFor(menu.subject) : []} />
 *
 * `items`: [{ label, onAct, disabled? }], or a function that returns them,
 * worked out on every render from `menu.subject`, so an answer that arrives
 * while it is open (whether a purchase recurs) can change them.
 */

export const PRESS_MS = 500;
/** The held element's class: no iOS link preview or text selection on it. */
export const PRESS_CLASS = 'row-press';
export const SLOP_PX = 10;

const loadPopup = () => import('./RowMenuPopup.jsx');
const RowMenuPopup = lazy(loadPopup);

const FOCUSABLE = 'button, a[href], input, select, textarea, [tabindex]';

/** What gets focus back when the menu closes: the control in the row that
    had it, else the row if it can take it, else the row's first control. */
function returnTarget(el) {
  const active = globalThis.document?.activeElement;
  if (active && active !== el && el.contains(active)) return active;
  if (el.matches?.(FOCUSABLE)) return el;
  return el.querySelector?.(FOCUSABLE) || null;
}

export function useRowMenu() {
  const [open, setOpen] = useState(null);          // { subject, anchor, back }
  const timer = useRef(null);
  const start = useRef(null);
  const fired = useRef(false);
  const cancel = () => { clearTimeout(timer.current); timer.current = null; };
  const show = (subject, el) => {
    cancel();
    setOpen({ subject, anchor: el, back: returnTarget(el) });
  };
  useEffect(() => () => clearTimeout(timer.current), []);

  /** The handlers for one row's held element, which also takes PRESS_CLASS. */
  const bind = (subject) => ({
    onPointerDown(e) {
      // A mouse right-clicks instead; a second finger is a pinch.
      if (e.pointerType === 'mouse' || e.isPrimary === false) return;
      loadPopup();
      fired.current = false;
      start.current = { x: e.clientX, y: e.clientY };
      const el = e.currentTarget;
      cancel();
      timer.current = setTimeout(() => {
        timer.current = null;
        fired.current = true;
        show(subject, el);
      }, PRESS_MS);
    },
    onPointerMove(e) {
      if (!timer.current || !start.current) return;
      if (Math.hypot(e.clientX - start.current.x, e.clientY - start.current.y) > SLOP_PX) cancel();
    },
    onPointerUp: cancel,
    onPointerCancel: cancel,
    onPointerLeave: cancel,
    onContextMenu(e) {
      e.preventDefault();
      // A touch's own contextmenu comes with the hold; one menu is enough.
      if (fired.current) return;
      show(subject, e.currentTarget);
    },
    onKeyDown(e) {
      if (e.key === 'ContextMenu' || (e.shiftKey && e.key === 'F10')) {
        e.preventDefault();
        e.stopPropagation();
        show(subject, e.currentTarget);
      }
    },
    onClickCapture(e) {
      if (!fired.current) return;
      fired.current = false;
      e.preventDefault();
      e.stopPropagation();
    },
  });

  const close = () => {
    const back = open?.back;
    setOpen(null);
    if (back?.isConnected) back.focus({ preventScroll: true });
  };
  return { bind, subject: open?.subject ?? null, anchor: open?.anchor ?? null, close };
}

export default function RowMenu({ menu, label, items: given }) {
  const anchor = menu.anchor;
  const items = anchor ? (typeof given === 'function' ? given() : given) : null;
  // The row looks held while its menu is open, as iOS dims it.
  useEffect(() => {
    if (!anchor) return undefined;
    anchor.setAttribute('data-menu-open', '');
    return () => anchor.removeAttribute('data-menu-open');
  }, [anchor]);
  if (!anchor || !items?.length) return null;
  const pick = (item) => {
    menu.close();
    item.onAct();
  };
  return (
    <Suspense fallback={null}>
      <RowMenuPopup anchor={anchor} label={label} items={items} onPick={pick} onClose={menu.close} />
    </Suspense>
  );
}
