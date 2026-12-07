/**
 * A row that scrolls sideways says so.
 *
 * Chip rows and tab rows scroll sideways on a phone, with the scrollbar
 * hidden, and nothing said there was more: Recipe Box's All · Dinner ·
 * Component … row ended at the screen edge as if that were all of it
 * (2026-10-25), as Trip's day strip and Explore's "Where" had before.
 *
 * Mark the row with `data-scroll-hint` and it gets `has-before` and
 * `has-after` while there is more that way; shell.css fades that edge with a
 * mask, so it fades to whatever is behind it in either theme. One watcher for
 * the document, like reveal.js: a row added later is found when it mounts.
 */

export const SELECTOR = '[data-scroll-hint]';

/** Which sides have more: the decision, apart from the DOM, so it can be tested. */
export function edges({ scrollLeft, clientWidth, scrollWidth }) {
  return { before: scrollLeft > 1, after: scrollLeft + clientWidth < scrollWidth - 1 };
}

export function measure(el) {
  const { before, after } = edges(el);
  el.classList.toggle('has-before', before);
  el.classList.toggle('has-after', after);
}

/** Start watching every marked row in `doc`, now and later. Returns a stop function. */
export function watchScrollHints(doc = globalThis.document) {
  if (!doc?.body) return () => {};
  const watched = new Map(); // row → { onScroll, chips }
  // A child's resize re-measures its row, not the child: measuring the chip
  // marked the chip and left the row as it was.
  const rowOf = (el) => (el.matches(SELECTOR) ? el : el.parentElement);
  const resize = typeof ResizeObserver === 'function'
    ? new ResizeObserver((entries) => new Set(entries.map((e) => rowOf(e.target))).forEach((row) => row && measure(row)))
    : null;

  // Every scan, not only the first: a row's chips can arrive after the row.
  // NYC Today's "Where" mounts with one invisible chip while the boroughs
  // load; the real ones replace it, the row keeps its size, and the fade came
  // or didn't depending on which the first scan saw (2026-10-29 screenshots).
  const attach = (el) => {
    if (!watched.has(el)) {
      const onScroll = () => measure(el);
      el.addEventListener('scroll', onScroll, { passive: true });
      resize?.observe(el);
      watched.set(el, { onScroll, chips: new Set() });
    }
    // Its children change size too (chips load, fonts arrive). One that has
    // left is let go, so the observer doesn't keep it alive.
    const { chips } = watched.get(el);
    chips.forEach((chip) => {
      if (chip.parentElement !== el) { resize?.unobserve(chip); chips.delete(chip); }
    });
    for (const child of el.children) {
      if (!chips.has(child)) { chips.add(child); resize?.observe(child); }
    }
    measure(el);
  };
  const detach = (el) => {
    const { onScroll, chips } = watched.get(el);
    el.removeEventListener('scroll', onScroll);
    resize?.unobserve(el);
    chips.forEach((chip) => resize?.unobserve(chip));
    watched.delete(el);
  };

  const scan = () => {
    doc.querySelectorAll(SELECTOR).forEach(attach);
    watched.forEach((_, el) => { if (!el.isConnected) detach(el); });
  };
  scan();
  // A screen that renders 800 places is many mutations: one scan a frame.
  let queued = 0;
  const raf = globalThis.requestAnimationFrame;
  const soon = () => {
    if (queued) return;
    queued = typeof raf === 'function' ? raf(() => { queued = 0; scan(); }) : (scan(), 0);
  };
  const mutations = typeof MutationObserver === 'function' ? new MutationObserver(soon) : null;
  mutations?.observe(doc.body, { childList: true, subtree: true });

  return () => {
    if (queued) globalThis.cancelAnimationFrame?.(queued);
    mutations?.disconnect();
    resize?.disconnect();
    [...watched.keys()].forEach(detach);
  };
}
