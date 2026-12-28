import { refreshAttention } from './attention.js';
import { noteServerTime } from './clock.js';

/**
 * What the server says while the app is open (server/events_api.py): the time,
 * which `useNow()` corrects this device's clock by, and a page the owner sent
 * from another device (Handoff.jsx).
 *
 * iOS runs no background code for a web app, so the stream is closed when the
 * app is hidden and opened again when it comes back, which is also when the
 * bell is asked for again.
 */

const RETRY_MS = 30 * 1000;
let stream = null;
let retry = null;

function listen() {
  if (stream || typeof EventSource === 'undefined') return;
  clearTimeout(retry);
  const asked = Date.now();
  let greeted = false;
  stream = new EventSource('/api/events');
  stream.addEventListener('hello', (message) => {
    // Only the first: the browser reconnects on its own, and `asked` is not when it did.
    if (greeted) return;
    greeted = true;
    try {
      noteServerTime(JSON.parse(message.data).now, asked);
    } catch {
      // A malformed greeting: the clock stays as it was.
    }
  });
  stream.addEventListener('handoff', (message) => {
    try {
      const detail = JSON.parse(message.data);
      globalThis.dispatchEvent?.(new CustomEvent('superapp:handoff', { detail }));
    } catch {
      // Ignore malformed handoff events.
    }
  });
  // A dropped stream (a signed-out session, a deploy) is not retried in a
  // tight loop: close it, and try again in a while or on the next foreground.
  stream.onerror = () => {
    stopListening();
    clearTimeout(retry);
    retry = setTimeout(() => { if (visible()) listen(); }, RETRY_MS);
  };
}

function stopListening() {
  if (stream) stream.close();
  stream = null;
}

const visible = () => document.visibilityState !== 'hidden';

function onVisible() {
  if (!visible()) { stopListening(); return; }
  listen();
  refreshAttention();
}

function onOnline() {
  if (visible()) listen();
  refreshAttention();
}

/** Called once, a few seconds after the page has loaded (main.jsx). */
export function startEvents() {
  if (visible()) listen();
  document.addEventListener('visibilitychange', onVisible);
  window.addEventListener('online', onOnline);
}

export const __testing = {
  reset() {
    stopListening();
    clearTimeout(retry);
    document.removeEventListener('visibilitychange', onVisible);
    window.removeEventListener('online', onOnline);
  },
};
