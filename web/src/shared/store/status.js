import { useSyncExternalStore } from 'react';

/**
 * What the app knows about its connection (phase 2.4), for the one banner the
 * shell shows (`ConnectionBanner`).
 *
 *   signedOut  an API call came back 401: Cloudflare Access's session ended.
 *              Every call sends `X-Requested-With`, so Access answers 401
 *              instead of a login page the app would try to read as JSON.
 *   savedAt    a read was answered from this device's copy because the
 *              network was not there; the oldest such copy's time, for
 *              "Updated 2 h ago". Cleared by the next read the network answers.
 */

let state = { signedOut: false, savedAt: null };
const listeners = new Set();

function set(patch) {
  const next = { ...state, ...patch };
  if (next.signedOut === state.signedOut && next.savedAt === state.savedAt) return;
  state = next;
  listeners.forEach((fn) => fn());
}

export function noteSignedOut() {
  set({ signedOut: true });
}

/** A read came from the device's copy, saved at `at` (ms). */
export function noteServedFromCopy(at) {
  set({ savedAt: state.savedAt == null ? at : Math.min(state.savedAt, at) });
}

/** A read reached the server: the connection, and the session, are fine. */
export function noteOnline() {
  set({ savedAt: null, signedOut: false });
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

export const __testing = {
  reset() {
    state = { signedOut: false, savedAt: null };
  },
};
