import { useCallback, useReducer, useSyncExternalStore } from 'react';
import { viewerStorage } from './viewer.js';

/**
 * Which cards are folded, on this device. One map for the whole app, keyed
 * `<section>:<card>`, so a card folded on the phone stays folded the next time
 * the app opens, in every section alike (2026-10-28: "minimize any
 * cards"). Per device on purpose: a card folded to save room on the phone
 * should not vanish from the Mac.
 *
 * Trip had its own map under `trip.folded.v1` from before this was shared;
 * its entries are read once into this one, as `trip:<id>`.
 */
const KEY = 'superapp.folded.v1';
const TRIP_KEY = 'trip.folded.v1';

const listeners = new Set();
let folds = null;

function storage() {
  try {
    return viewerStorage() || null;
  } catch {
    return null;
  }
}

function load() {
  const store = storage();
  let found;
  try {
    found = JSON.parse(store?.getItem(KEY) || 'null') || null;
  } catch {
    found = null;
  }
  if (found) return found;
  // First run since folds were shared: bring Trip's along.
  const migrated = {};
  try {
    for (const [id, folded] of Object.entries(JSON.parse(store?.getItem(TRIP_KEY) || '{}') || {})) {
      migrated[`trip:${id}`] = Boolean(folded);
    }
  } catch {
    // An unreadable old map costs a tap per card, nothing more.
  }
  return migrated;
}

function read() {
  if (folds === null) folds = load();
  return folds;
}

function subscribe(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

export function setFolded(id, folded) {
  folds = { ...read(), [id]: Boolean(folded) };
  try {
    storage()?.setItem(KEY, JSON.stringify(folds));
  } catch {
    // Remembering what was folded is a convenience; losing it costs a tap.
  }
  for (const fn of listeners) fn();
}

/** For tests: forget every fold, in memory and in storage. */
export function resetFolds() {
  folds = null;
  try {
    storage()?.removeItem(KEY);
  } catch {
    // Nothing stored, nothing to forget.
  }
  for (const fn of listeners) fn();
}

/** [open, toggle] for one card. */
export function useFold(id, defaultOpen = true) {
  const all = useSyncExternalStore(subscribe, read, read);
  const open = all[id] === undefined ? defaultOpen : !all[id];
  // The tapped card redraws itself rather than waiting to be told. useSyncExternalStore starts
  // listening in an effect after the commit; when a slow draw made React yield before its effects,
  // a tap in between changed the store with no one listening, and the card stayed shut until the
  // late subscription caught up (Nov 19: money/taxYear and money/insights, "aria-expanded=false"
  // after a click, only under load; shared/fold.late.test.jsx).
  const [, redraw] = useReducer((n) => n + 1, 0);
  const toggle = useCallback(() => { setFolded(id, open); redraw(); }, [id, open]);
  return [open, toggle];
}

/**
 * Whether each of `ids` is open, read together, for a list that keeps one
 * open at a time (Money's "Your changes").
 */
export function useFoldsOpen(ids, defaultOpen = true) {
  const all = useSyncExternalStore(subscribe, read, read);
  return ids.map((id) => (all[id] === undefined ? defaultOpen : !all[id]));
}
