import { deviceClass, routeOf } from './device.js';

/**
 * How often each section is opened (docs/PRODUCT.md, "The builder's
 * guardrail"), so a review can see whether a change got used.
 *
 * An open is arriving in a section from another one, or coming back to the
 * app after half an hour away. The server keeps a number a day for each
 * section and kind of device (core/vitals.py): never a purchase, a place or a
 * page. Its own few lines, not vitals.js, which loads once the page is idle
 * and would miss a quick look. The owner's only, as the speed reports are.
 */
const ENDPOINT = '/api/vitals';
export const AWAY_MS = 30 * 60 * 1000;

export function watchOpens(win = globalThis) {
  const doc = win.document;
  let queue = [];
  let here = '';
  let left = 0;
  const arrive = (pathname) => {
    const route = routeOf(pathname);
    if (route === here || route === '/') return;
    here = route;
    queue.push({ name: 'open', route, device: deviceClass(win) });
  };
  const flush = () => {
    if (!queue.length) return;
    const body = JSON.stringify({ items: queue });
    queue = [];
    try { win.navigator.sendBeacon?.(ENDPOINT, new Blob([body], { type: 'application/json' })); } catch { /* a count, not a record */ }
  };
  const onVisible = () => {
    if (doc.visibilityState === 'hidden') {
      left = Date.now();
      flush();
    } else if (left && Date.now() - left >= AWAY_MS) {
      const path = here;
      here = '';
      arrive(path);
    }
  };
  doc.addEventListener('visibilitychange', onVisible);
  win.addEventListener('pagehide', flush);
  return {
    arrive,
    stop() {
      doc.removeEventListener('visibilitychange', onVisible);
      win.removeEventListener('pagehide', flush);
    },
  };
}
