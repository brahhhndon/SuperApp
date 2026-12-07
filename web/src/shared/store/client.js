import { QueryClient } from '@tanstack/react-query';
import { persistQueryClientRestore, persistQueryClientSubscribe } from '@tanstack/react-query-persist-client';
import { del, get, set } from 'idb-keyval';
import { viewerKey } from '../viewer.js';
import { alsoStopSaving } from './copies.js';

/**
 * The app's data on this device (phase 2.4; docs/ARCHITECTURE.md §2, Client sync).
 *
 * One TanStack Query client, kept in IndexedDB. It holds ['mirror'], the
 * rows `/api/sync` has sent by page id with the change number to ask from
 * next (`sync.js`), and edits made offline.
 *
 * Loaded after the first paint, with `sync.js` (main.jsx): TanStack in the
 * first download put the largest paint over its budget (2026-10-22). The
 * offline copy of each screen's reads is `copies.js`, which is small and on
 * every screen's path.
 *
 * Paused mutations (edits made offline) are kept too, and resume when the
 * connection is back. The copy is thrown away when the build changes
 * (`buster`), so a new response shape never meets an old saved one.
 */

export const MAX_AGE = 1000 * 60 * 60 * 24 * 30;      // a month: a trip's worth of offline
const KEY = viewerKey('superapp-data');
// A test or a browser without IndexedDB (a private window) keeps everything
// in memory; the app works, it just starts from nothing next time.
const hasIndexedDB = typeof indexedDB !== 'undefined';

// gcTime is Infinity, not MAX_AGE: TanStack drops an unwatched entry after
// gcTime with setTimeout, which cannot wait past 2^31 ms (24.8 days) — a month
// overflowed and fired at once, emptying the cache as it was filled. How old
// a kept copy may be is the persister's `maxAge`, which is what the docs pair
// with an unbounded gcTime.
export const queryClient = new QueryClient({
  defaultOptions: {
    queries: { gcTime: Infinity, staleTime: 30 * 1000, retry: 1, networkMode: 'offlineFirst' },
    mutations: { gcTime: Infinity },
  },
});

// TanStack saves the whole cache on every change, and the trip's places
// alone are most of a megabyte; a launch makes a dozen reads. Like their own
// storage persisters, write at most once a second, the latest state only.
const THROTTLE_MS = 1000;
let pending = null;
let waiting = null;
let stopped = false;

function saveSoon(client) {
  if (stopped) return Promise.resolve();
  pending = client;
  if (waiting) return waiting;
  waiting = new Promise((resolve) => {
    setTimeout(() => {
      const latest = pending;
      pending = null;
      waiting = null;
      if (stopped) { resolve(); return; }
      set(KEY, latest).catch(() => {}).then(resolve);
    }, THROTTLE_MS);
  });
  return waiting;
}

/**
 * Write nothing more, for the rest of this page, a save already waiting on the
 * throttle included. With copies.js's stopSaving before a reload that changes
 * who is looking (viewer.js confirmViewer): the cache held here is the person
 * the page assumed.
 */
export function stopPersisting() {
  stopped = true;
  pending = null;
}
alsoStopSaving(stopPersisting);

/** The IndexedDB persister TanStack's docs describe, on idb-keyval. */
export const persister = {
  persistClient: (client) => (hasIndexedDB ? saveSoon(client) : Promise.resolve()),
  restoreClient: () => (hasIndexedDB ? get(KEY) : Promise.resolve(undefined)),
  removeClient: () => (hasIndexedDB ? del(KEY) : Promise.resolve()),
};

const buster = typeof __BUILD_ID__ === 'undefined' ? 'dev' : __BUILD_ID__;
const options = { queryClient, persister, maxAge: MAX_AGE, buster };

/**
 * Fill the cache from IndexedDB, then keep IndexedDB up to date. Started at
 * launch beside the first render. Never rejects: a slow or broken store
 * costs the offline copy, not the app.
 */
export async function restoreCache({ timeoutMs = 400 } = {}) {
  let unsubscribe = () => {};
  let stopped = false;
  // Saving starts only once the restore has finished, however long that
  // takes: started at the 400 ms cap, a slow restore let the first save
  // write a nearly empty cache over the whole saved copy.
  const restoring = persistQueryClientRestore(options)
    .catch(() => {})                          // a corrupt or unreadable copy: start empty
    .then(() => {
      if (!stopped) {
        try {
          unsubscribe = persistQueryClientSubscribe(options);
        } catch {
          // No IndexedDB here; the cache still works in memory.
        }
      }
    });
  await Promise.race([restoring, new Promise((resolve) => { setTimeout(resolve, timeoutMs); })]);
  return () => {
    stopped = true;
    unsubscribe();
  };
}

/** Ask the browser not to clear this site's storage under pressure. Once. */
export async function askToPersist() {
  try {
    if (navigator.storage?.persisted && !(await navigator.storage.persisted())) {
      await navigator.storage.persist?.();
    }
  } catch {
    // Safari before 15.2, or a refusal: the copy is best effort either way.
  }
}
