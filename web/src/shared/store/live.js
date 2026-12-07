import { useSyncExternalStore } from 'react';
import { apiFetch } from '../api.js';

/**
 * Shared Live Activity store (G1): Date Night's AirportBoard and Today/Trip
 * publish their live next drop and active trip leg here so LivePill reads from
 * any route without polling /api/home every 60 seconds.
 */
const listeners = new Set();
let state = { nextDrop: null, tripHero: null };
let boardHydrated = false;
let boardHydratedAt = 0;
let boardInflight = null;
let watchingVisibility = false;

const DROP_STALE_MS = 60_000;

function notify() {
  listeners.forEach((l) => l());
}

export function setLiveDrop(nextDrop) {
  boardHydrated = true;
  boardHydratedAt = Date.now();
  if (state.nextDrop === nextDrop) return;
  state = { ...state, nextDrop: nextDrop || null };
  notify();
}

export function setLiveTrip(tripHero) {
  const next = tripHero || null;
  const prev = state.tripHero;
  if (
    prev === next
    || (prev && next
      && prev.kind === next.kind
      && prev.title === next.title
      && prev.starts_at === next.starts_at
      && prev.detail === next.detail
      && prev.href === next.href)
  ) {
    return;
  }
  state = { ...state, tripHero: next };
  notify();
}

export function useLiveState() {
  return useSyncExternalStore(
    (listener) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    () => state,
    () => state,
  );
}

function isDropStale(nowMs = Date.now()) {
  if (!boardHydrated) return true;
  const dropAt = state.nextDrop?.drop_at_utc ? Date.parse(state.nextDrop.drop_at_utc) : NaN;
  if (!Number.isNaN(dropAt) && nowMs > dropAt) return true;
  return nowMs - boardHydratedAt > DROP_STALE_MS;
}

function ensureVisibilityRefresh() {
  const doc = globalThis.document;
  if (watchingVisibility || !doc?.addEventListener) return;
  watchingVisibility = true;
  doc.addEventListener('visibilitychange', () => {
    if (doc.visibilityState === 'visible' && isDropStale()) {
      hydrateLiveDropOnce();
    }
  });
}

/**
 * Populate LivePill's drop state when visible (once initially, and again on
 * tab return or after a drop passes). Never polls on an interval.
 */
export function hydrateLiveDropOnce({ force = false } = {}) {
  ensureVisibilityRefresh();
  if (boardInflight) return boardInflight;
  if (!force && !isDropStale()) return null;
  if (globalThis.document?.visibilityState === 'hidden') return null;
  boardInflight = apiFetch('/api/dining/board', {}, { keep: false })
    .then((res) => (res.ok ? res.json() : null))
    .then((body) => {
      boardHydrated = true;
      boardHydratedAt = Date.now();
      if (body && typeof body === 'object') {
        state = { ...state, nextDrop: body.next || null };
        notify();
      }
      return body?.next || null;
    })
    .catch(() => null)
    .finally(() => { boardInflight = null; });
  return boardInflight;
}

export const __testing = {
  reset() {
    state = { nextDrop: null, tripHero: null };
    boardHydrated = false;
    boardHydratedAt = 0;
    boardInflight = null;
    notify();
  },
};
