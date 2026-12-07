/**
 * The app's own performance marks, set where they happen and reported later by
 * the vitals client (vitals.js), which is loaded only once the page is idle.
 */

/**
 * Today drawn with its data. Only on a page that opened on Today: after
 * navigating there from another screen the time since navigation start
 * would include however long that screen was open.
 */
let marked = false;
export function markTodayReady(win = globalThis) {
  if (marked) return;
  marked = true;
  const [nav] = win.performance?.getEntriesByType?.('navigation') || [];
  if (!nav || `/${new URL(nav.name).pathname.split('/')[1] || ''}` !== '/today') return;
  win.performance.mark?.('today-ready');
}

export function _resetMarksForTests() { marked = false; }
