/**
 * Two small facts about where the app is running, shared by the Display menu
 * and the vitals client without pulling either into the other's bundle.
 */

/** Friendly device label for screen handoffs ("iPhone", "iPad", or "Mac"). */
export function deviceLabel(nav = globalThis.navigator, win = globalThis) {
  const ua = String(nav?.userAgent || '');
  if (/\biPad\b/i.test(ua) || (/Macintosh/i.test(ua) && Number(nav?.maxTouchPoints || 0) > 1)) {
    return 'iPad';
  }
  if (/\biPhone\b/i.test(ua)) return 'iPhone';
  const w = Number(win?.innerWidth || 0);
  const h = Number(win?.innerHeight || 0);
  if (deviceClass(win) === 'phone') {
    return w > 0 && h > 0 && Math.min(w, h) >= 600 ? 'iPad' : 'iPhone';
  }
  return 'Mac';
}

/** 'phone' on a touch screen, 'computer' with a mouse or trackpad. */
export function deviceClass(win = globalThis) {
  const mq = (q) => Boolean(win.matchMedia?.(q)?.matches);
  if (mq('(hover: hover) and (pointer: fine)')) return 'computer';
  if (mq('(pointer: coarse)')) return 'phone';
  return 'other';
}

/** The first path segment only. */
export const routeOf = (pathname = globalThis.location?.pathname || '/') =>
  `/${String(pathname).split('/')[1] || ''}`;

/**
 * Opened from the Home Screen or the Dock, rather than in a browser tab.
 *
 * Three signals, any one enough: iOS reports an installed app as
 * `display-mode: fullscreen` rather than `standalone` (WebKit bug 264218), and
 * older iOS only sets `navigator.standalone`. Checking only `standalone` told
 * an installed iPhone app it was a browser tab.
 */
export function isInstalled(nav = globalThis.navigator, win = globalThis) {
  const mode = (q) => Boolean(win.matchMedia?.(q)?.matches);
  return nav?.standalone === true
    || mode('(display-mode: standalone)')
    || mode('(display-mode: fullscreen)');
}
