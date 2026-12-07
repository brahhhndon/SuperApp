/**
 * The pressed state, drawn by the app instead of the browser.
 *
 * iOS shows a gray tap highlight (switched off in tokens.css) and `:active`
 * behaves badly on touch: it fires on a control the finger merely starts a
 * scroll on, and a quick tap ends before the frame that would have shown it.
 * So one listener on the document stamps `data-pressed` on the control under
 * the finger, and tokens.css styles that instead of `:active`:
 *
 *   - set on pointer down, on the nearest pressable control;
 *   - canceled if the pointer moves more than a few pixels (a scroll, not a
 *     tap) or the page scrolls, or the pointer is canceled;
 *   - on release, held until at least MIN_MS have passed, so even the
 *     quickest tap is acknowledged.
 *
 * Disabled controls are never pressed: a disabled control that depresses is
 * lying.
 */

export const PRESSABLE = [
  'button',
  'a[href]',
  'summary',
  '[role="button"]',
  '[role="tab"]',
  '[role="radio"]',
  '[role="menuitem"]',
  '[data-pressable]',
].join(', ');

const SLOP_PX = 8;
export const MIN_MS = 120;

function isDisabled(el) {
  return el.matches(':disabled, [aria-disabled="true"]');
}

/**
 * Wire the handler to `doc`. Returns a function that removes it. Idempotent
 * per document, so a hot reload or a second call cannot double the listeners.
 */
export function installPress(doc = globalThis.document, now = () => performance.now()) {
  if (!doc || doc.__pressInstalled) return () => {};
  doc.__pressInstalled = true;

  let active = null; // { el, x, y, at }
  let releaseTimer = null;

  const clear = () => {
    if (active) active.el.removeAttribute('data-pressed');
    active = null;
  };

  const onDown = (event) => {
    if (event.button !== undefined && event.button !== 0) return;
    const el = event.target?.closest?.(PRESSABLE);
    if (!el || isDisabled(el)) return;
    clearTimeout(releaseTimer);
    clear();
    active = { el, x: event.clientX, y: event.clientY, at: now() };
    el.setAttribute('data-pressed', '');
  };

  const onMove = (event) => {
    if (!active) return;
    if (Math.abs(event.clientX - active.x) > SLOP_PX || Math.abs(event.clientY - active.y) > SLOP_PX) clear();
  };

  const onUp = () => {
    if (!active) return;
    const held = now() - active.at;
    const pressed = active;
    if (held >= MIN_MS) { clear(); return; }
    releaseTimer = setTimeout(() => { if (active === pressed) clear(); }, MIN_MS - held);
  };

  const options = { capture: true, passive: true };
  doc.addEventListener('pointerdown', onDown, options);
  doc.addEventListener('pointermove', onMove, options);
  doc.addEventListener('pointerup', onUp, options);
  doc.addEventListener('pointercancel', clear, options);
  doc.addEventListener('scroll', clear, options);

  return () => {
    clearTimeout(releaseTimer);
    clear();
    doc.removeEventListener('pointerdown', onDown, options);
    doc.removeEventListener('pointermove', onMove, options);
    doc.removeEventListener('pointerup', onUp, options);
    doc.removeEventListener('pointercancel', clear, options);
    doc.removeEventListener('scroll', clear, options);
    delete doc.__pressInstalled;
  };
}
