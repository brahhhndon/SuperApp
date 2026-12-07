import { clientFor } from './api.js';
import { isInstalled } from './device.js';
import { viewerStorage } from './viewer.js';

export { isInstalled };

/**
 * Web Push from the phone's side: can this browser, is it already on, turn
 * it on, turn it off, send a test.
 *
 * iOS is the case that matters and the awkward one: Safari gives a page no
 * PushManager at all unless the app was added to the Home Screen and opened
 * from there (16.4+). So "unsupported" on an iPhone usually means "not
 * installed yet", and `support()` says that, with what to do, rather than
 * the browser's silence.
 */

export const api = clientFor('push');

export function isIOS(nav = globalThis.navigator) {
  const ua = nav?.userAgent || '';
  return /iPhone|iPad|iPod/.test(ua) || (nav?.platform === 'MacIntel' && (nav?.maxTouchPoints || 0) > 1);
}

/** {ok} or {ok: false, reason, how} — `reason` is one of install, denied, browser. */
export function support(nav = globalThis.navigator, win = globalThis) {
  if (!nav || !('serviceWorker' in nav)) return { ok: false, reason: 'browser', how: 'This browser has no service worker.' };
  if (!('PushManager' in win) || typeof win.Notification === 'undefined') {
    if (isIOS(nav) && !isInstalled(nav, win)) {
      return { ok: false, reason: 'install',
        how: 'On an iPhone, alerts need the app on the Home Screen: tap Share, then “Add to Home Screen”, then open it from there.' };
    }
    return { ok: false, reason: 'browser', how: 'This browser cannot receive push notifications.' };
  }
  if (win.Notification.permission === 'denied') {
    return { ok: false, reason: 'denied', how: isIOS(nav)
      ? 'Notifications are blocked for this app. Allow them in Settings → Notifications → Super App.'
      : /Macintosh/.test(nav.userAgent || '') && isInstalled(nav, win)
        ? 'Notifications are blocked for this app. Allow them in System Settings → Notifications → Super App.'
        : 'Notifications are blocked for this site. Allow them in the browser’s site settings, then reopen this menu.' };
  }
  return { ok: true };
}

/** The VAPID public key as the browser wants it: base64url → bytes. */
export function toKey(b64url) {
  const padded = `${b64url}${'='.repeat((4 - (b64url.length % 4)) % 4)}`.replace(/-/g, '+').replace(/_/g, '/');
  const raw = globalThis.atob(padded);
  return Uint8Array.from(raw, (c) => c.charCodeAt(0));
}

export function label(nav = globalThis.navigator) {
  const ua = nav?.userAgent || '';
  if (/iPhone/.test(ua)) return 'iPhone';
  if (/iPad/.test(ua) || (nav?.platform === 'MacIntel' && (nav?.maxTouchPoints || 0) > 1)) return 'iPad';
  if (/Macintosh/.test(ua)) return 'Mac';
  if (/Windows/.test(ua)) return 'Windows';
  return 'browser';
}

export async function current(nav = globalThis.navigator) {
  const registration = await nav.serviceWorker.ready;
  return registration.pushManager.getSubscription();
}

/** Ask, subscribe, tell the server. Throws with a sentence when it cannot. */
export async function enable({ nav = globalThis.navigator, win = globalThis, client = api } = {}) {
  const permission = await win.Notification.requestPermission();
  if (permission !== 'granted') throw new Error('Notifications were not allowed.');
  const status = await client.get('/status');
  if (!status.public_key) throw new Error('The server has no push key yet — is PUSH_CONTACT or the Access email set?');
  const registration = await nav.serviceWorker.ready;
  const subscription = await registration.pushManager.subscribe({
    userVisibleOnly: true,
    applicationServerKey: toKey(status.public_key),
  });
  await client.post('/subscribe', { subscription: subscription.toJSON(), label: label(nav) });
  return subscription;
}

const RESYNC_KEY = 'push.resynced';
const RESYNC_MS = 24 * 60 * 60 * 1000;

/**
 * Tell the server this phone's subscription again, once a day while the app
 * is used: it learns the address the app is reached at (for Declarative Web
 * Push links, which must be whole URLs), and a subscription the browser has
 * quietly renewed replaces the old one. Nothing happens on a device that never
 * turned alerts on, and nothing here asks for permission.
 */
export async function resync({ nav = globalThis.navigator, client = api, now = Date.now(),
  storage = viewerStorage() } = {}) {
  if (!nav?.serviceWorker || globalThis.Notification?.permission !== 'granted') return false;
  try {
    if (now - Number(storage?.getItem(RESYNC_KEY) || 0) < RESYNC_MS) return false;
  } catch { /* storage off: resync anyway */ }
  const subscription = await current(nav);
  if (!subscription) return false;
  await client.post('/subscribe', { subscription: subscription.toJSON(), label: label(nav) });
  try { storage?.setItem(RESYNC_KEY, String(now)); } catch { /* a convenience */ }
  return true;
}

export async function disable({ nav = globalThis.navigator, client = api } = {}) {
  const subscription = await current(nav);
  if (!subscription) return false;
  await client.post('/unsubscribe', { endpoint: subscription.endpoint });
  await subscription.unsubscribe();
  return true;
}

export async function sendTest({ nav = globalThis.navigator, client = api } = {}) {
  const subscription = await current(nav);
  return client.post('/test', subscription ? { endpoint: subscription.endpoint } : {});
}

/**
 * This device's alert preferences, kept by the server per subscription
 * (phase 2.8). With `changes`, change them first. Null when this device has
 * no subscription.
 */
export async function prefs(changes, { nav = globalThis.navigator, client = api } = {}) {
  const subscription = await current(nav);
  if (!subscription) return null;
  const body = { endpoint: subscription.endpoint, ...(changes ? { prefs: changes } : {}) };
  return (await client.post('/prefs', body)).prefs;
}
