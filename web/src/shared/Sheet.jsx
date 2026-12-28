import { useCallback, useEffect, useId, useRef, useState } from 'react';
import { Drawer } from '@base-ui/react/drawer';
import { atLeast, useMediaQuery } from './breakpoints.js';
import { useHandBack } from './opener.js';
import { tabbablesIn } from './tabbing.js';
import { useBackCloses } from './useBackCloses.js';
import { useScrollLock } from './scrollLock.js';
import './sheet.css';

/**
 * The one sheet (docs/DESIGN.md §6, `Sheet`): Base UI's Drawer, from the
 * bottom on a phone and as a panel at the right from `--expanded` up.
 *
 *   - Two heights on a phone: most of the screen, or all of it. Drag the
 *     handle (or the header) between them; drag down past the lower one, or
 *     tap outside, to close.
 *   - A visible Close, always: a swipe is never the only way out.
 *   - Back and the iOS edge-swipe close it (a history entry, useBackCloses).
 *   - Escape closes it (Base UI's).
 *   - Tab goes round inside it, and through a toast's Undo beside it, never
 *     to the page behind: focus leaving it closes nothing (Dec 24: Tab past
 *     Save recipe closed the form and lost what was typed).
 *   - On close, focus goes back to what opened it, in Safari too (opener.js).
 *   - The page behind not scrolling, nor pulling to refresh: scrollLock.js
 *     (Base UI only does it for a modal one).
 *   - Never stacks: a new object replaces the content.
 *   - A header taller than half of what the lower height shows (a long title
 *     at the largest Text Size) opens it at full height instead: at the
 *     lower one the body started below the screen, 577px of title above it
 *     on a 852px phone (Oct 30).
 *
 * `titleId` only when something else needs the title's id: it has its own.
 *
 * `closeLabel` names the Close button for what it closes ("Close recipe").
 *
 * `onClose` gets Base UI's change details when Base UI closed it (Escape, a
 * tap outside, Close), so a sheet can decline one: Arrange keeps Escape for
 * a row it is carrying (`details.cancel()`, `details.allowPropagation()`).
 * Closed by Back it gets ('back', { cancel }): `cancel()` keeps the sheet's
 * history entry for a sheet that stays open (useBackCloses).
 *
 * `dismissible={false}` keeps a tap outside from closing it, for while
 * something it opened sits over it (the trip's Show driver).
 *
 * `initialFocus` is Base UI's: what has the keyboard once it opens (Money's
 * purchase opened from a row's menu at its category), else Base UI's choice.
 *
 * `scope` is the section's wrapper class (`section-trip`): the sheet is
 * portalled to the end of the page, outside the section, so its content
 * keeps its section's styles through it.
 */
const SNAPS = [0.62, 1];

/** A toast's own buttons: a status fixed over the page, outside the sheet. */
const toastStops = (sheet) => [...document.querySelectorAll('[role="status"]')]
  .filter((el) => !sheet.contains(el) && getComputedStyle(el).position === 'fixed')
  .flatMap(tabbablesIn);

/** Tab at either end of the sheet goes on to a toast's buttons, then round to the other end. */
function keepTabInside(e, sheet) {
  if (e.key !== 'Tab' || e.defaultPrevented || !sheet) return;
  const active = document.activeElement;
  const toasts = toastStops(sheet);
  const back = e.shiftKey;
  const into = () => {
    sheet.focus({ preventScroll: true });       // puts its controls back in the Tab order
    return tabbablesIn(sheet).at(back ? -1 : 0) || sheet;
  };
  let next;
  if (sheet.contains(active)) {
    const stops = tabbablesIn(sheet);
    const at = stops.indexOf(active);
    const leaving = back ? at === 0 || active === sheet : at === stops.length - 1;
    if (!leaving) return;
    next = toasts.at(back ? -1 : 0) || stops.at(back ? -1 : 0) || sheet;
  } else {
    const at = toasts.indexOf(active);
    if (at < 0) return;                         // a menu or a dialog over the sheet has its own
    next = toasts[at + (back ? -1 : 1)] || into();
  }
  e.preventDefault();
  next.focus();
}

export default function Sheet({ open, onClose, title, titleId, scope = '', head, children, className = '',
  dismissible = true, closeLabel = 'Close', initialFocus }) {
  useBackCloses(Boolean(open), onClose);
  // Not modal, so Base UI leaves the page scrollable: lock it here (scrollLock.js).
  useScrollLock(Boolean(open));
  const ownId = useId();
  const labelledBy = titleId || (title !== undefined ? ownId : undefined);
  const popup = useRef(null);
  const handBack = useHandBack(open);
  const box = useCallback((el) => {
    popup.current = el;
    const back = handBack(el);
    return () => { popup.current = null; back?.(); };
  }, [handBack]);
  useEffect(() => {
    if (!open) return undefined;
    const onKey = (e) => keepTabInside(e, popup.current);
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [open]);
  // From `--expanded` up, a panel at the side, swiped right to close; below
  // it, from the bottom at two heights.
  const side = useMediaQuery(atLeast('expanded'));
  const grab = useRef(null);
  const [snap, setSnap] = useState(SNAPS[0]);
  // Each opening starts at the lower height (set while rendering, as React
  // advises for state that follows a prop).
  const [wasOpen, setWasOpen] = useState(Boolean(open));
  if (Boolean(open) !== wasOpen) {
    setWasOpen(Boolean(open));
    if (open) setSnap(SNAPS[0]);
  }
  useEffect(() => {
    if (!open || side) return undefined;
    let frame = 0;
    let tries = 0;
    const measure = () => {
      const header = grab.current?.offsetHeight;
      if (!header && tries < 5) { tries += 1; frame = requestAnimationFrame(measure); return; }
      if (header > window.innerHeight * SNAPS[0] / 2) setSnap(SNAPS[1]);
    };
    frame = requestAnimationFrame(measure);
    return () => cancelAnimationFrame(frame);
  }, [open, side, title]);
  const heights = side ? {} : { snapPoints: SNAPS, snapPoint: snap, onSnapPointChange: (next) => setSnap(next ?? SNAPS[0]) };
  const change = (next, details) => {
    if (next) return;
    if (details.reason === 'focus-out') {
      const to = details.event?.relatedTarget;
      // Something that opens over it (the palette) replaces it, as before: sheets never stack.
      if (!to?.closest?.('[role="dialog"], [role="alertdialog"], [role="menu"]') || popup.current?.contains(to)) {
        details.cancel();
        // Safari's Tab passes over buttons, so it can leave from the last field: back inside.
        if (open && !toastStops(popup.current).includes(to)) popup.current.focus({ preventScroll: true });
        return;
      }
    }
    onClose(details);
  };
  return (
    // Not modal: Base UI's modal modes hide the rest of the page from
    // assistive tech, and a sheet's own edits raise an Undo toast outside it
    // that has to be reachable while the sheet is still up.
    <Drawer.Root open={Boolean(open)} onOpenChange={change}
      modal={false} disablePointerDismissal={!dismissible} swipeDirection={side ? 'right' : 'down'} {...heights}>
      <Drawer.Portal>
        <div className={scope || undefined}>
          <Drawer.Backdrop className="sheet-backdrop" />
          <Drawer.Viewport className={`sheet-viewport${side ? ' is-side' : ''}`}>
            <Drawer.Popup className={`sheet ${className}`.trim()} aria-labelledby={labelledBy}
              ref={box} initialFocus={initialFocus} finalFocus={false}>
              <div className="sheet-grab" ref={grab}>
                <span className="sheet-handle" aria-hidden="true" />
                <div className="sheet-head">
                  <div className="sheet-head-main">
                    {title !== undefined && <Drawer.Title id={labelledBy} className="sheet-title">{title}</Drawer.Title>}
                    {head}
                  </div>
                  <Drawer.Close className="sheet-close" aria-label={closeLabel}>×</Drawer.Close>
                </div>
              </div>
              <Drawer.Content className="sheet-body">{children}</Drawer.Content>
            </Drawer.Popup>
          </Drawer.Viewport>
        </div>
      </Drawer.Portal>
    </Drawer.Root>
  );
}
