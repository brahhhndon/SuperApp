import { useSyncExternalStore } from 'react';

/**
 * One clock for the whole app, corrected by the server's (phase 2.4).
 *
 * A countdown to a 9:00:00 reservation drop is only as good as the phone's
 * clock, and phones drift. The event stream (events.js) and Date Night's launch pad
 * report the server's time; the difference, less half the round trip, is
 * the offset `now()` adds. Every countdown reads `useNow()` instead of
 * `Date.now()` (.claude/rules/components.md).
 *
 * The tick is shared and lazy: one interval, running only while a component
 * using `useNow` is mounted and the page is visible, so a hidden tab or a
 * screen with no countdown costs nothing.
 */

let offsetMs = 0;
// The newest server stamp learned. The server's clock only moves forward, so a
// stamp no newer than it is a replayed answer (an offline copy), never the time now.
let newestServer = -Infinity;
// How far off the offset may be: half the round trip it was learned from.
let doubt = Infinity;
const listeners = new Set();
let timer = null;
const TICK_MS = 1000;
let snapshot = Date.now();

/** Milliseconds to add to this device's clock to read the server's. */
export function clockOffset() {
  return offsetMs;
}

/** The server's time now, as best this device knows it. */
export function now() {
  return Date.now() + offsetMs;
}

/**
 * Learn the offset from a server timestamp. `sentAt` and `receivedAt` are
 * this device's clock around the request; the server's stamp is taken to be
 * from the middle of it, so it is right to within half the round trip. A slower
 * answer that agrees with what is known, to within its own doubt, changes
 * nothing: one 6-second reply used to move every countdown by up to 3 seconds
 * (review, Dec 24 2026). One that disagrees by more is news (the phone's own
 * clock was set) and is taken.
 */
export function noteServerTime(serverIso, sentAt, receivedAt = Date.now()) {
  const server = Date.parse(serverIso);
  if (!Number.isFinite(server)) return;
  // A stamp older than one already learned is not the server's time now: an answer
  // replayed from this device's copy (api.js) set the clock back to when it was saved,
  // and the Launch pad's countdown went round again (review, 2026-11-15).
  if (server <= newestServer) return;
  newestServer = server;
  const middle = sentAt == null ? receivedAt : (sentAt + receivedAt) / 2;
  const offset = Math.round(server - middle);
  const off = sentAt == null ? 0 : Math.abs(receivedAt - sentAt) / 2;
  if (off > doubt && Math.abs(offset - offsetMs) <= off + doubt) return;
  doubt = off;
  offsetMs = offset;
  snapshot = now();
  listeners.forEach((fn) => fn());
}

function visible() {
  return typeof document === 'undefined' || document.visibilityState !== 'hidden';
}

function tick() {
  snapshot = now();
  listeners.forEach((fn) => fn());
}

function arm() {
  if (timer || !listeners.size || !visible()) return;
  timer = setInterval(tick, TICK_MS);
}

function disarm() {
  if (timer) clearInterval(timer);
  timer = null;
}

if (typeof document !== 'undefined') {
  document.addEventListener('visibilitychange', () => {
    if (visible()) {
      tick();
      arm();
    } else {
      disarm();
    }
  });
}

function subscribe(fn) {
  const prev = snapshot;
  listeners.add(fn);
  snapshot = now();
  arm();
  if (snapshot !== prev) {
    queueMicrotask(() => { if (listeners.has(fn)) fn(); });
  }
  return () => {
    listeners.delete(fn);
    if (!listeners.size) disarm();
  };
}

/**
 * The corrected time in milliseconds, re-read once a second. With `every`
 * longer than that it is rounded down to `every`, and React re-renders only
 * when the rounded value moves: `every: 60000` re-renders once a minute.
 * Unrounded otherwise — a countdown that floored "now" and then rounded the
 * time left up showed a second too many and finished a second late.
 */
export function useNow({ every = TICK_MS } = {}) {
  const read = every > TICK_MS ? () => Math.floor(snapshot / every) * every : () => snapshot;
  return useSyncExternalStore(subscribe, read, read);
}

/** A moment's calendar date on this device, "YYYY-MM-DD". */
export function localDay(ms) {
  const d = new Date(ms);
  return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
}
const readDay = () => localDay(snapshot);

/**
 * Today's local date, "YYYY-MM-DD", that moves on at midnight while a screen
 * stays open, and on coming back to the front (the shared tick re-reads on
 * `visibilitychange`). React re-renders only when the date itself changes.
 * Today held its date from when it mounted, so an app left open overnight
 * showed yesterday as "Today" and filed Done against it (review, 2026-11-20).
 */
export function useLocalDay() {
  return useSyncExternalStore(subscribe, readDay, readDay);
}

export const __testing = {
  reset() {
    offsetMs = 0;
    newestServer = -Infinity;
    doubt = Infinity;
    disarm();
    listeners.clear();
    snapshot = Date.now();
  },
  running: () => Boolean(timer),
};
