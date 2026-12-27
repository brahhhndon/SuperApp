import { useEffect, useEffectEvent, useSyncExternalStore } from 'react';

/**
 * What the app knows about its connection (phase 2.4), for the one banner the
 * shell shows (`ConnectionBanner`).
 *
 *   signedOut  an API call came back 401: Cloudflare Access's session ended.
 *              Every call sends `X-Requested-With`, so Access answers 401
 *              instead of a login page the app would try to read as JSON.
 *   savedAt    what is on screen came from this device's copy because the
 *              network was not there; the oldest such copy's time, for
 *              "Updated 2 h ago".
 *   reached    the server has answered something since, so the network is back
 *              and only the screen is old.
 *
 * Saved copies are counted by address, and one goes only when that address is
 * answered live or the page is left. Any answer used to clear the label: the
 * bell's read each minute took it away with days-old plans still on screen
 * (review, Dec 24 2026). The first answer after a copy was shown fires
 * `superapp:back`, and a screen using `useBackOnline` reads itself again.
 */

export const BACK_EVENT = 'superapp:back';
// One read that keeps failing beside others that work must not reload the screen over and over.
export const BACK_EVERY_MS = 60 * 1000;

const NOTHING = { signedOut: false, savedAt: null, reached: false };
let state = NOTHING;
let lastBack = -Infinity;
let fromCopy = new Map();                    // address → when that copy was saved
const listeners = new Set();

function set(patch) {
  const next = { ...state, ...patch };
  if (Object.keys(next).every((key) => next[key] === state[key])) return;
  state = next;
  listeners.forEach((fn) => fn());
}

const oldest = () => (fromCopy.size ? Math.min(...fromCopy.values()) : null);

export function noteSignedOut() {
  set({ signedOut: true });
}

/** A read of `url` came from the device's copy, saved at `at` (ms). */
export function noteServedFromCopy(at, url = '') {
  fromCopy.set(url, at);
  set({ savedAt: oldest(), reached: false });
}

/** `url` was answered by the server: the connection, and the session, are fine. */
export function noteOnline(url = '') {
  fromCopy.delete(url);
  const back = fromCopy.size > 0 && !state.reached;
  set({ savedAt: oldest(), signedOut: false, reached: fromCopy.size > 0 });
  if (back && Date.now() - lastBack >= BACK_EVERY_MS) {
    lastBack = Date.now();
    globalThis.dispatchEvent?.(new Event(BACK_EVENT));
  }
}

/** Another page is on screen: what the last one was drawn from no longer matters. */
export function notePageLeft() {
  fromCopy = new Map();
  set({ savedAt: null, reached: false });
}

export function connection() {
  return state;
}

function subscribe(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

export function useConnection() {
  return useSyncExternalStore(subscribe, connection, connection);
}

/** Read this screen again when the network is back and it was drawn from a saved copy. */
export function useBackOnline(reload) {
  const again = useEffectEvent(() => { reload(); });
  useEffect(() => {
    const onBack = () => again();
    globalThis.addEventListener(BACK_EVENT, onBack);
    return () => globalThis.removeEventListener(BACK_EVENT, onBack);
  }, []);
}

export const __testing = {
  reset() {
    state = NOTHING;
    lastBack = -Infinity;
    fromCopy = new Map();
  },
};
