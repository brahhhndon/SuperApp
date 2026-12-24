/**
 * What Tab reaches inside a box, in order: for keeping it inside a sheet (Sheet.jsx) or a
 * full-screen view (useFullScreenDialog.js).
 */
const TABBABLE = 'a[href], button, input, select, textarea, summary, [contenteditable="true"], [tabindex]';

const shown = (el) => (typeof el.checkVisibility === 'function'
  ? el.checkVisibility({ visibilityProperty: true })
  : getComputedStyle(el).visibility !== 'hidden');

export function tabbablesIn(box) {
  return [...box.querySelectorAll(TABBABLE)].filter((el) => el.tabIndex >= 0 && !el.matches(':disabled, [type="hidden"]')
    && !el.closest('[inert]') && !el.hasAttribute('data-base-ui-focus-guard') && shown(el));
}
