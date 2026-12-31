/**
 * The on-screen keyboard, measured.
 *
 * Safari has no VirtualKeyboard API, and has had `interactive-widget` only
 * since 27.3 (not tried here yet: a beta tester found `resizes-content` leaves
 * the field behind the keyboard, WebKit 259770). So the only way to know how
 * much of the screen the keyboard covers is the visual viewport: what is left
 * of the layout viewport once the keyboard and any pinch-zoom offset are taken
 * away. This publishes it on `<html>`:
 *
 *   --kb-inset       px of the layout viewport the keyboard covers (0 if none)
 *   data-keyboard    present while it is open (inset above KEYBOARD_PX)
 *
 * and stylesheets lift sheets by --kb-inset and hide the bars fixed to the
 * bottom (the dock, kitchen's foot bar) while typing. A fixed bottom bar next
 * to a focused input is exactly what iOS misplaces when the keyboard opens.
 *
 * **Reset on close.** In iOS 26 and 27 `visualViewport.offsetTop` can stay
 * above 0 after the keyboard closes, and installed apps have kept a shrunken
 * height (WebKit; Apple forums 800125), which leaves fixed headers and footers
 * out of line. So when focus leaves an editable field the inset is
 * re-measured after the keyboard's own animation, and forced to zero if
 * nothing editable has focus by then.
 *
 * **Blind, in an installed app on iOS 27.** There the keyboard opens over the
 * page and the visual viewport does not change at all: 932 tall, offset 0,
 * with the keyboard up (iPhone simulator, Oct 29), so the inset reads 0 and
 * nothing hid. On a touch screen a focused field is therefore taken to mean
 * the keyboard is up even when the viewport says otherwise; the inset stays
 * what was measured. (iOS also lifts the whole page about 52pt there, below
 * anything a page can see or undo.)
 */

export const KEYBOARD_PX = 120;
export const SETTLE_MS = 350;

export const EDITABLE = 'input:not([type="checkbox"]):not([type="radio"]):not([type="button"]):not([type="submit"]):not([type="range"]):not([type="color"]):not([type="file"]), textarea, select, [contenteditable=""], [contenteditable="true"]';

export const isEditable = (el) => Boolean(el?.matches?.(EDITABLE));

/* What brings the keyboard up, for the fallback below: not a select or a
   date, time or month field, which open a picker. A focused select stays
   focused after a choice, and counting it hid the foot bar for good. */
const PICKER = 'select, input[type="date"], input[type="time"], input[type="datetime-local"], input[type="month"], input[type="week"]';
export const isTyped = (el) => isEditable(el) && !el.matches(PICKER);

/** The keyboard's height as the visual viewport implies it. */
export function keyboardInset(win) {
  const vv = win?.visualViewport;
  if (!vv) return 0;
  return Math.max(0, Math.round(win.innerHeight - vv.height - vv.offsetTop));
}

export function installKeyboard(win = globalThis.window, doc = globalThis.document) {
  const vv = win?.visualViewport;
  if (!vv || !doc) return () => {};
  const root = doc.documentElement;
  let settle = null;

  const touch = () => Boolean(win.matchMedia?.('(pointer: coarse)').matches);

  const publish = (inset, open = inset > KEYBOARD_PX) => {
    root.style.setProperty('--kb-inset', `${inset}px`);
    if (open) root.setAttribute('data-keyboard', '');
    else root.removeAttribute('data-keyboard');
  };

  const update = () => {
    const typing = isEditable(doc.activeElement);
    const inset = typing ? keyboardInset(win) : 0;
    publish(inset, inset > KEYBOARD_PX || (isTyped(doc.activeElement) && touch()));
  };

  const onFocusOut = () => {
    clearTimeout(settle);
    settle = setTimeout(() => {
      if (isEditable(doc.activeElement)) { update(); return; }
      publish(0);
    }, SETTLE_MS);
  };

  vv.addEventListener('resize', update);
  vv.addEventListener('scroll', update);
  doc.addEventListener('focusin', update);
  doc.addEventListener('focusout', onFocusOut);
  publish(0);

  return () => {
    clearTimeout(settle);
    vv.removeEventListener('resize', update);
    vv.removeEventListener('scroll', update);
    doc.removeEventListener('focusin', update);
    doc.removeEventListener('focusout', onFocusOut);
    root.style.removeProperty('--kb-inset');
    root.removeAttribute('data-keyboard');
  };
}
