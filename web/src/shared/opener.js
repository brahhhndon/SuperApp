import { useCallback, useState } from 'react';
import { isTyped } from './keyboard.js';

/**
 * Focus goes back to what opened a sheet, a dialog or a full-screen view
 * (CLAUDE.md rule 8), in Safari too.
 *
 * Safari does not focus a button when it is tapped or clicked: it focuses the
 * nearest focusable box around it, here `<main tabindex="-1">`. Base UI takes
 * whatever had focus as the opener, and handing focus back to a box means its
 * first control, so closing a recipe on the iPhone focused Search, which reads
 * as an open keyboard (keyboard.js) and hid the bottom bar (Dec 24).
 *
 * So the control last pressed or focused is remembered here, from app start
 * (main.jsx), and what opens asks for it: `useHandBack(open)`.
 *
 *   - A control pressed inside something open (a sheet, a menu) also keeps
 *     what opened that, so when it has gone with its sheet the one before it
 *     gets the focus.
 *   - An opener that has left the page, is hidden, or belongs to the page
 *     before gives way to `<main>` itself: never to a control nobody chose,
 *     and on a touch screen never to a text field.
 *   - Never scrolls, and never takes focus from what already has it.
 */

const CONTROL = 'button, a[href], summary, select, input, textarea, [contenteditable="true"], [role="button"], [role="tab"], [role="radio"], [role="menuitem"], [role="option"], [tabindex]:not([tabindex="-1"])';
const OVERLAY = '[role="dialog"], [role="alertdialog"], [role="menu"], [role="listbox"]';

// { ref, over, path, before }: the control, what it is inside of, the page, and what opened that.
let last = null;

const overlayOf = (el) => el?.closest?.(OVERLAY) || null;

function remember(target, el) {
  const over = overlayOf(target);
  let before = null;
  // Another press inside the same sheet replaces the one before, so the chain is as long as
  // what is open is deep.
  if (over && last) before = last.over?.deref() === over ? last.before : last;
  last = {
    ref: el ? new WeakRef(el) : null,
    over: over ? new WeakRef(over) : null,
    path: globalThis.location?.pathname,
    before,
  };
}

/** Listen for presses and focus on `doc`. Returns what stops it. Idempotent per document. */
export function installOpener(doc = globalThis.document) {
  if (!doc || doc.__openerInstalled) return () => {};
  doc.__openerInstalled = true;
  const controlOf = (event) => event.target?.closest?.(CONTROL) || null;
  const onPress = (event) => {
    const el = controlOf(event);
    // A press on something nobody sees isn't what opened a sheet.
    if ((el || event.target)?.closest?.('[aria-hidden="true"]')) return;
    remember(event.target, el);
  };
  // The keyboard's way to a control, and focus given by code (RowMenu's back to its row). A
  // focused box (Safari's <main>, a sheet) is not a control and changes nothing.
  const onFocus = (event) => {
    if (event.target?.matches?.(CONTROL) && !event.target.hasAttribute('data-base-ui-focus-guard')) {
      remember(event.target, event.target);
    }
  };
  doc.addEventListener('pointerdown', onPress, { capture: true, passive: true });
  doc.addEventListener('click', onPress, { capture: true, passive: true });
  doc.addEventListener('focusin', onFocus);
  return () => {
    doc.removeEventListener('pointerdown', onPress, { capture: true });
    doc.removeEventListener('click', onPress, { capture: true });
    doc.removeEventListener('focusin', onFocus);
    delete doc.__openerInstalled;
    last = null;
  };
}

const focus = (el) => el?.focus?.({ preventScroll: true });

/** Whether nothing in particular has focus: the page, or the box Safari gives it to. */
const free = (doc) => !doc.activeElement || doc.activeElement === doc.body || doc.activeElement.id === 'main';

/** Give focus to the first of `opener`'s chain that can still take it, else to the page's `<main>`. */
export function giveBack(opener, doc = globalThis.document) {
  if (!free(doc)) return;
  const touch = Boolean(globalThis.matchMedia?.('(pointer: coarse)')?.matches);
  const main = doc.getElementById('main');
  for (let entry = opener; entry; entry = entry.before) {
    const el = entry.ref?.deref();
    if (!el?.isConnected || entry.path !== globalThis.location?.pathname || (touch && isTyped(el))) continue;
    // Base UI takes a sheet's controls out of the Tab order while focus is outside it, and puts
    // them back only when focus comes from another element, not from nowhere.
    if (el.closest('[data-base-ui-portal]')) focus(main);
    focus(el);
    if (doc.activeElement === el) return;      // a hidden or disabled control takes none
  }
  focus(main);
}

/**
 * What opened this, remembered as it opens: a ref for its box, whose leaving the page hands
 * focus back. With a Base UI popup, set `finalFocus={false}` beside it: Base UI's own would run
 * first, and gives up for good after a close that was canceled.
 */
export function useHandBack(open) {
  const [was, setWas] = useState(false);
  const [opener, setOpener] = useState(null);
  if (Boolean(open) !== was) {
    setWas(Boolean(open));
    if (open) setOpener(last);
  }
  return useCallback((box) => {
    if (!box) return undefined;
    // After the box has gone; not when only this ref was replaced (StrictMode, a new opener).
    return () => queueMicrotask(() => { if (!box.isConnected) giveBack(opener); });
  }, [opener]);
}
