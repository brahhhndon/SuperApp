/**
 * When something opens, make sure you can see what opened.
 *
 * The app is built out of disclosures — bucket headers, source lists, filter
 * panels — and several of them reveal content that extends past the bottom of
 * the window. Nothing scrolled, so the answer to a click you just made was
 * somewhere you had to go and find. Measured before this existed: dining's
 * "Drop alarms" bucket opened 270px below the fold.
 *
 * **One listener for the whole document, rather than a prop on each
 * disclosure.** Every one of them already announces itself correctly with
 * `aria-expanded` — they have to, for a screen reader — so that attribute is a
 * reliable signal that is already maintained, and using it means a disclosure
 * written next year gets this for free. A `revealOnOpen` prop would have been
 * a thing to remember, and the ones that most need it are the ones deepest in
 * a tree where it is most easily forgotten.
 *
 * Three rules keep it from being annoying, which is the real risk with
 * anything that moves the page under you:
 *
 *   * **It only ever scrolls down, and only when something is actually cut
 *     off.** If the revealed panel already fits, nothing happens at all.
 *   * **It never scrolls the trigger off the top.** Scrolling to show the
 *     bottom of a tall panel while losing the control you just pressed is
 *     worse than not scrolling: you lose your place. So the movement is capped
 *     at whatever keeps the trigger on screen, and a panel taller than the
 *     window simply shows as much as fits.
 *   * **It respects `prefers-reduced-motion`**, jumping instead of gliding.
 */

/** How much air to leave below the revealed panel. */
const MARGIN = 16;

/**
 * What a trigger reveals: the element it names with `aria-controls`, or the
 * thing immediately after it. The fallback matters — most of these disclosures
 * are a header followed by a body, with no id anywhere.
 */
export function panelFor(trigger, doc) {
  const id = trigger.getAttribute && trigger.getAttribute('aria-controls');
  if (id) {
    const byId = (doc || trigger.ownerDocument).getElementById(id);
    if (byId) return byId;
  }
  return trigger.nextElementSibling || null;
}

/**
 * How far to scroll so `panel` is visible without losing `trigger`.
 * Returns 0 when nothing needs to move — which is most of the time.
 */
export function scrollNeeded(triggerRect, panelRect, viewportHeight, stickyTop = 0) {
  const overflow = panelRect.bottom - viewportHeight + MARGIN;
  if (overflow <= 0) return 0;                 // already fits
  // Never push the trigger above the sticky chrome.
  const room = triggerRect.top - stickyTop;
  if (room <= 0) return 0;
  return Math.min(overflow, room);
}

/**
 * Watch the document for disclosures opening.
 *
 * `schedule` is injected so the measurement can happen after the panel has
 * actually rendered — React writes the attribute and the children in the same
 * commit, but layout is not final until the browser has laid it out.
 */
export function watchDisclosures({
  doc = globalThis.document,
  win = globalThis.window,
  schedule = (fn) => setTimeout(fn, 60),
} = {}) {
  if (!doc || !doc.body || typeof MutationObserver === 'undefined') return () => {};

  const reveal = (trigger) => {
    if (!trigger.isConnected) return;
    const panel = panelFor(trigger, doc);
    if (!panel || !panel.getBoundingClientRect) return;

    const panelRect = panel.getBoundingClientRect();
    if (panelRect.height < 1) return;          // nothing rendered yet

    const styles = win.getComputedStyle
      ? win.getComputedStyle(doc.documentElement)
      : null;
    const stickyTop = styles
      ? parseFloat(styles.getPropertyValue('--shell-bar-h')) || 0
      : 0;

    const delta = scrollNeeded(
      trigger.getBoundingClientRect(), panelRect, win.innerHeight, stickyTop,
    );
    if (delta <= 0) return;

    const reduced = win.matchMedia
      && win.matchMedia('(prefers-reduced-motion: reduce)').matches;
    win.scrollBy({ top: delta, behavior: reduced ? 'auto' : 'smooth' });
  };

  const observer = new MutationObserver((records) => {
    for (const record of records) {
      if (record.attributeName !== 'aria-expanded') continue;
      const trigger = record.target;
      if (trigger.getAttribute('aria-expanded') !== 'true') continue;
      // Only on the transition — re-announcing "true" is not an opening.
      if (record.oldValue === 'true') continue;
      schedule(() => reveal(trigger));
    }
  });

  observer.observe(doc.body, {
    attributes: true,
    subtree: true,
    attributeFilter: ['aria-expanded'],
    attributeOldValue: true,
  });
  return () => observer.disconnect();
}
