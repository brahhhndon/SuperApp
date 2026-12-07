import { useCallback, useEffect, useSyncExternalStore } from 'react';
import { clientFor } from './api.js';
import { viewerStorage } from './viewer.js';

/**
 * Searches the owner named and kept ("Weeknight casual", "Free this weekend"),
 * one list per section, the same on every device: kept on the server
 * (`/api/prefs/searches`, core/prefs.py) and on this device, which shows them
 * before the server answers and when it cannot be reached.
 *
 * A saved search's `value` is whatever its section's filters are, as plain
 * JSON; the section turns it back into filters (SavedSearches.jsx).
 */
const prefs = clientFor('prefs');
const KEY = 'super-app:saved-searches';

const listeners = new Set();
let saved = null;
let asked = false;

function storage() {
  try {
    return viewerStorage() || null;
  } catch {
    return null;
  }
}

function load() {
  try {
    const found = JSON.parse(storage()?.getItem(KEY) || 'null');
    return found && typeof found === 'object' && !Array.isArray(found) ? found : {};
  } catch {
    return {};
  }
}

function read() {
  if (saved === null) saved = load();
  return saved;
}

function subscribe(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

function keep(next) {
  saved = next;
  try {
    storage()?.setItem(KEY, JSON.stringify(next));
  } catch {
    /* Still shown for this visit; the server keeps them for the next. */
  }
  for (const fn of listeners) fn();
}

function keepSection(section, list) {
  const next = { ...read(), [section]: list };
  if (!list.length) delete next[section];
  keep(next);
}

/** The server's lists, once per visit. A device that cannot reach it keeps its own. */
export async function syncSearches() {
  // Live only: a replayed copy is the server's lists as they were, and replaced this
  // device's newer ones until the next sync (review, 2026-11-15).
  const { searches } = await prefs.get('/searches', { keep: false });
  keep(searches && typeof searches === 'object' ? searches : {});
}

/** For tests: forget everything, and ask the server again next time. */
export function resetSavedSearches() {
  saved = null;
  asked = false;
  try {
    storage()?.removeItem(KEY);
  } catch {
    /* Nothing stored. */
  }
  for (const fn of listeners) fn();
}

/**
 * The same filters, whatever order their keys or lists came in: a search
 * saved as {price: ['$', '$$']} is the one on screen as {price: ['$$', '$']}.
 * Empty values count as absent, so a section adding a filter later still
 * recognizes searches saved before it existed.
 */
export function sameSearch(a, b) {
  const norm = (value) => {
    if (Array.isArray(value)) return value.map(norm).sort();
    if (value && typeof value === 'object') {
      return Object.fromEntries(Object.keys(value).sort()
        .filter((k) => !isEmpty(value[k])).map((k) => [k, norm(value[k])]));
    }
    return value;
  };
  return JSON.stringify(norm(a || {})) === JSON.stringify(norm(b || {}));
}

const isEmpty = (v) => v === '' || v === false || v == null || (Array.isArray(v) && v.length === 0);

let counter = 0;
const newId = () => `${Date.now().toString(36)}${(counter += 1).toString(36)}`;

/** { list, add(name, value), remove(id), restore(list) } for one section. */
export function useSavedSearches(section) {
  const all = useSyncExternalStore(subscribe, read, read);
  const list = all[section] || [];

  useEffect(() => {
    if (asked) return;
    asked = true;
    syncSearches().catch(() => {
      // Offline or the server busy: this device's copy stands until next visit.
      asked = false;
    });
  }, []);

  // Here at once, then on the server; a refusal puts back what was there.
  const store = useCallback(async (next) => {
    const before = read()[section] || [];
    keepSection(section, next);
    try {
      const { searches } = await prefs.put(`/searches/${section}`, { searches: next });
      keepSection(section, Array.isArray(searches) ? searches : next);
    } catch (err) {
      keepSection(section, before);
      throw err;
    }
  }, [section]);

  const add = useCallback((name, value) => {
    const clean = String(name || '').replace(/\s+/g, ' ').trim();
    const others = (read()[section] || []).filter((s) => s.name.toLowerCase() !== clean.toLowerCase());
    return store([...others, { id: newId(), name: clean, value }]);
  }, [section, store]);

  const remove = useCallback(
    (id) => store((read()[section] || []).filter((s) => s.id !== id)),
    [section, store],
  );

  return { list, add, remove, restore: store };
}
