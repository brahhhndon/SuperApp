/**
 * How fast this device found the app: Core Web Vitals and the app's own
 * `today-ready` mark, sent to /api/vitals (core/vitals.py), read on /vitals.
 *
 * web-vitals is loaded once the page is idle, so it costs the first content
 * nothing; its observers are buffered, so nothing that happened earlier is
 * missed. Reports queue and leave in one beacon when the page is hidden, the
 * moment iOS may discard it. Only the first path segment is sent, never a
 * full URL, and nothing personal: a number, a name, the device class.
 */
import { deviceClass, isInstalled, routeOf } from './device.js';

export { deviceClass, routeOf };

const ENDPOINT = '/api/vitals';
const queue = [];

/** The parts of web-vitals' attribution worth keeping: what, and where the time went. */
export function attributionOf(metric) {
  const a = metric.attribution || {};
  const pick = {
    LCP: { target: a.target, ttfb: a.timeToFirstByte, loadDelay: a.resourceLoadDelay,
      loadTime: a.resourceLoadDuration, renderDelay: a.elementRenderDelay },
    INP: { target: a.interactionTarget, input: a.inputDelay, processing: a.processingDuration,
      presentation: a.presentationDelay, state: a.loadState },
    CLS: { target: a.largestShiftTarget, value: a.largestShiftValue },
  }[metric.name];
  if (!pick) return '';
  const round = Object.fromEntries(Object.entries(pick)
    .filter(([, v]) => v !== undefined && v !== null)
    .map(([k, v]) => [k, typeof v === 'number' ? Math.round(v) : String(v).slice(0, 120)]));
  return JSON.stringify(round).slice(0, 400);
}

export function report(metric, win = globalThis) {
  queue.push({
    name: metric.name,
    value: metric.value,
    rating: metric.rating || '',
    route: routeOf(win.location?.pathname),
    device: deviceClass(win),
    installed: isInstalled(win.navigator, win),
    nav: metric.navigationType || '',
    attribution: attributionOf(metric),
  });
}

/** Send what is queued. A beacon survives the page going away; fetch is the fallback. */
export function flush(nav = globalThis.navigator, doFetch = globalThis.fetch) {
  if (!queue.length) return false;
  const body = JSON.stringify({ items: queue.splice(0, queue.length) });
  try {
    if (nav?.sendBeacon?.(ENDPOINT, new Blob([body], { type: 'application/json' }))) return true;
  } catch { /* fall through */ }
  doFetch?.(ENDPOINT, { method: 'POST', body, keepalive: true, headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'XMLHttpRequest' } })
    .catch(() => {});
  return true;
}

/**
 * The app's own mark: Today drawn with its data, from the start of the page
 * load. Today.jsx leaves a `today-ready` performance mark (marks.js); this
 * reports it once the vitals client has loaded, so Today never waits on it.
 */
let todayReported = false;
export function reportTodayReady(win = globalThis) {
  if (todayReported) return;
  const [mark] = win.performance?.getEntriesByName?.('today-ready', 'mark') || [];
  if (!mark) return;
  todayReported = true;
  const [nav] = win.performance.getEntriesByType?.('navigation') || [];
  report({ name: 'today-ready', value: mark.startTime, rating: '', navigationType: nav?.type || '' }, win);
}

export function _resetForTests() {
  queue.length = 0;
  todayReported = false;
}
export const _queue = queue;

/** Start measuring. Called once from main.jsx, in a production build only. */
export function startVitals(win = globalThis) {
  const begin = () => import('web-vitals/attribution').then(({ onLCP, onINP, onCLS, onFCP, onTTFB }) => {
    [onLCP, onINP, onCLS, onFCP, onTTFB].forEach((on) => on((m) => report(m, win)));
    reportTodayReady(win);
  }).catch(() => {});
  // Not at `load`: on a slow phone that can come before the opening section's
  // data, and downloading web-vitals then cost Trip 0.14 s of LCP in
  // Lighthouse. Its observers are buffered, so loading it once the page is
  // idle still sees everything from the start. Safari has no
  // requestIdleCallback, hence the timer.
  const later = () => (win.requestIdleCallback
    ? win.requestIdleCallback(begin, { timeout: 6000 })
    : setTimeout(begin, 3000));
  if (win.document?.readyState === 'complete') later();
  else win.addEventListener?.('load', later, { once: true });
  win.addEventListener?.('visibilitychange', () => {
    if (win.document.visibilityState === 'hidden') flush(win.navigator, win.fetch?.bind(win));
  });
  win.addEventListener?.('pagehide', () => flush(win.navigator, win.fetch?.bind(win)));
}
