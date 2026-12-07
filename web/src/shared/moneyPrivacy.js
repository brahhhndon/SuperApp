import { useSyncExternalStore } from 'react';
import { viewerStorage } from './viewer.js';

/**
 * Lightweight reader for Money's device-local "Hide amounts" setting
 * (`super-app:money-hide-amounts`). Kept in shared/ so Today can respect the
 * eye toggle on its Money glance card without pulling the Money section bundle
 * into the entry chunk.
 */
const KEY = 'super-app:money-hide-amounts';
export const PRIVACY_EVENT = 'superapp:money-privacy';

function readHidden() {
  if (typeof document !== 'undefined' && document.visibilityState === 'hidden') return true;
  try {
    return viewerStorage()?.getItem(KEY) === 'on';
  } catch {
    return false;
  }
}

function subscribe(callback) {
  const onStorage = (event) => {
    if (!event?.key || event.key.endsWith(KEY)) callback();
  };
  globalThis.addEventListener?.('storage', onStorage);
  globalThis.addEventListener?.(PRIVACY_EVENT, callback);
  document?.addEventListener?.('visibilitychange', callback);
  return () => {
    globalThis.removeEventListener?.('storage', onStorage);
    globalThis.removeEventListener?.(PRIVACY_EVENT, callback);
    document?.removeEventListener?.('visibilitychange', callback);
  };
}

export function useMoneyHidden() {
  return useSyncExternalStore(subscribe, readHidden, () => false);
}
