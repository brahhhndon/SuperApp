import { get, set } from 'idb-keyval';
import { viewerKey } from '../viewer.js';
import { DATA_VERSION } from './version.js';

/**
 * The device's copy of what the server answered, for when there is no
 * network (phase 2.4). Every GET the API client makes is kept here by its
 * URL; a GET the network cannot answer is answered from it (`api.js`).
 *
 * A small store of its own rather than TanStack Query's cache: it is on every
 * screen's path, and TanStack in the first download put the largest paint
 * over its 2.6 s budget (Lighthouse, 2026-10-22). TanStack keeps the mirror
 * and edits, loaded after the first paint (`client.js`, `sync.js`).
 *
 *   * kept in IndexedDB, saved a few seconds later when the page is idle (at
 *     once if the app goes to the background), and only after the saved copy
 *     has been read — a save before that would replace it;
 *   * a copy goes a week after it was saved, and the store keeps the 300 most
 *     recent, so URLs that are new every time (Around me's lat/lon) cannot
 *     pile up;
 *   * kept across a deploy, and thrown away only when DATA_VERSION
 *     (version.js) says the answers changed shape.
 */

const KEY = viewerKey('superapp-copies');
export const KEEP_MS = 1000 * 60 * 60 * 24 * 7;
export const MAX_COPIES = 300;
const SAVE_MS = 3000;
const hasIndexedDB = typeof indexedDB !== 'undefined';

let copies = new Map();
let started = false;
let settled;
const restored = new Promise((resolve) => { settled = resolve; });
let saving = null;
// Set when the page is about to reload as someone else: nothing more is written.
let stopped = false;

/** Read the saved copy. Called once at launch; never rejects. */
export function restoreCopies(now = Date.now()) {
  if (started) return restored;
  started = true;
  (hasIndexedDB ? get(KEY) : Promise.resolve(undefined))
    .then((saved) => {
      if (!saved || saved.version !== DATA_VERSION || !Array.isArray(saved.entries)) return;
      for (const [url, copy] of saved.entries) {
        // A read made since launch is newer than the saved one.
        if (!copies.has(url) && copy && now - copy.at <= KEEP_MS) copies.set(url, copy);
      }
    })
    .catch(() => {})                         // a corrupt or unreadable copy: start empty
    .finally(() => settled());
  return restored;
}

/** Resolves once the saved copy has been read, or after `capMs`; at once if
 * no restore was started (tests, a page without one). */
export function whenRestored(capMs = 1500) {
  if (!started) return Promise.resolve();
  return Promise.race([restored, new Promise((resolve) => { setTimeout(resolve, capMs); })]);
}

function prune(now) {
  const fresh = [...copies].filter(([, c]) => now - c.at <= KEEP_MS).sort((a, b) => b[1].at - a[1].at);
  copies = new Map(fresh.slice(0, MAX_COPIES));
}

// Writing a megabyte to IndexedDB copies it on the main thread, so it waits
// a few seconds and then for an idle moment: never during a screen's first
// paint, which is when the copies arrive.
function whenIdle(fn) {
  if (globalThis.requestIdleCallback) globalThis.requestIdleCallback(fn, { timeout: 10000 });
  else setTimeout(fn, 0);
}

function write() {
  if (stopped) return Promise.resolve();
  prune(Date.now());
  return set(KEY, { version: DATA_VERSION, entries: [...copies] }).catch(() => {});
}

function saveSoon() {
  if (!hasIndexedDB || saving) return;
  saving = restored.then(() => new Promise((resolve) => {
    setTimeout(() => whenIdle(() => {
      if (!saving) { resolve(); return; }     // already written on the way out
      saving = null;
      write().then(resolve);
    }), SAVE_MS);
  }));
}

// iOS may close the installed app soon after it goes to the background, so a
// save still waiting is written then rather than lost.
function flush() {
  if (!saving) return;
  saving = null;
  restored.then(write);
}

if (typeof document !== 'undefined') {
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'hidden') flush();
  });
}

/**
 * Write nothing more, for the rest of this page. Called before a reload that changes
 * who is looking (viewer.js confirmViewer): the copies held in memory are the person
 * this page assumed, bound to that person's key, and a save on the way out (the
 * reload hides the page, which flushes) wrote them back after they had been deleted,
 * where an offline read on that person's session would replay them (review, 2026-11-15).
 */
export function stopSaving() {
  stopped = true;
  saving = null;
  copies = new Map();
  alsoStop.forEach((fn) => { try { fn(); } catch { /* the reload goes ahead */ } });
}

// Other stores that write the person's data, stopped with this one. The query
// client's persister (client.js) loads after the first paint, so it signs up
// here rather than main.jsx importing it: a pending save of its throttle wrote
// the departing person's mirror back after forgetDataCopies deleted it
// (review, 2026-11-20).
const alsoStop = new Set();
export function alsoStopSaving(fn) {
  if (stopped) fn();
  else alsoStop.add(fn);
}

export function rememberCopy(url, data, now = Date.now()) {
  copies.delete(url);                        // re-added last: newest at the end
  copies.set(url, { data, at: now });
  if (copies.size > MAX_COPIES) prune(now);
  saveSoon();
}

/** `{data, at}` for a GET this device answered within the week, or null. */
export function recallCopy(url, now = Date.now()) {
  const copy = copies.get(url);
  return copy && now - copy.at <= KEEP_MS ? copy : null;
}

export const __testing = {
  reset() { copies = new Map(); stopped = false; alsoStop.clear(); },
  size: () => copies.size,
};
