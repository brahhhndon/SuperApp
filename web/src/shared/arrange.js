import { useCallback, useEffect, useMemo, useSyncExternalStore } from 'react';
import { clientFor } from './api.js';
import { viewerStorage } from './viewer.js';

/**
 * Your order, and what you hid, for a list of things the app draws: Home's
 * tiles first. One map for the whole app, keyed by a scope ("home"), kept on
 * this device the way folds are (folds.js): an arrangement made for the phone
 * should not reorder the Mac (2026-11-01: "for mobile and remember my
 * settings").
 *
 * Stored as ids only. The list itself comes from the code each time, so a
 * section added later appears (at the end, shown) and one removed simply
 * drops out of the saved order: nothing stored can name a thing that no
 * longer exists.
 */
const KEY = 'superapp.arrange.v1';

const listeners = new Set();
let saved = null;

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
    // An unreadable arrangement costs the default order, nothing more.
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

function write(scope, value) {
  saved = { ...read(), [scope]: value };
  if (value === undefined) delete saved[scope];
  try {
    storage()?.setItem(KEY, JSON.stringify(saved));
  } catch {
    // Remembering is a convenience; a private window still arranges for now.
  }
  for (const fn of listeners) fn();
}

/**
 * The items in your order, each with `hidden`. Saved ids first, in the saved
 * order, then any the code has that the saved order does not (new ones), in
 * the code's order.
 *
 * An item can start hidden (`startHidden`): one you rarely need, kept out of
 * the way until Arrange shows it (Recurring's "Ended or cancelled", owner,
 * 2026-11-06). Once you've arranged, what you chose holds; only an item your
 * saved order has never seen falls back to how it starts.
 */
export function arranged(items, stored) {
  const byId = new Map(items.map((item) => [item.id, item]));
  const order = (stored?.order || []).filter((id) => byId.has(id));
  const seen = new Set(order);
  const ids = [...order, ...items.map((item) => item.id).filter((id) => !seen.has(id))];
  const hidden = new Set(stored?.hidden || []);
  return ids.map((id) => {
    const item = byId.get(id);
    return { ...item, hidden: hidden.has(id) || (!seen.has(id) && Boolean(item.startHidden)) };
  });
}

/** Move one item up (-1) or down (+1) within the full list, hidden ones included. */
export function moved(list, id, step) {
  const ids = list.map((item) => item.id);
  const from = ids.indexOf(id);
  const to = from + step;
  if (from < 0 || to < 0 || to >= ids.length) return ids;
  [ids[from], ids[to]] = [ids[to], ids[from]];
  return ids;
}

/**
 * Put one item at `to` (an index in the full list, hidden ones included),
 * the rest closing up around it: where a drag lets go (ArrangeList.jsx).
 * Anything out of range leaves the order as it was.
 */
export function placed(list, id, to) {
  const ids = list.map((item) => item.id);
  const from = ids.indexOf(id);
  if (from < 0 || !Number.isInteger(to) || to < 0 || to >= ids.length || to === from) return ids;
  ids.splice(from, 1);
  ids.splice(to, 0, id);
  return ids;
}

/** For tests: forget every arrangement. */
export function resetArrangements() {
  saved = null;
  try {
    storage()?.removeItem(KEY);
  } catch {
    // Nothing stored, nothing to forget.
  }
  for (const fn of listeners) fn();
}

/**
 * { all, shown, move, place, setHidden, reset, changed } for one scope.
 * `move` is a step (Move up, Move down); `place` is a drag's drop, one save
 * however far it went. `reset` goes
 * back to the app's order, and to what it shows at first.
 *
 * `all` is every item in your order, hidden ones marked; `shown` is what to
 * draw. At least one item always stays shown: hiding the last would leave
 * Home with no way into any section.
 */
export function useArrangement(scope, items) {
  const all = useSyncExternalStore(subscribe, read, read);
  const stored = all[scope];
  const list = useMemo(() => arranged(items, stored), [items, stored]);
  const shown = useMemo(() => list.filter((item) => !item.hidden), [list]);

  const save = useCallback((order, hidden) => write(scope, { order, hidden }), [scope]);
  const move = useCallback((id, step) => {
    save(moved(list, id, step), list.filter((item) => item.hidden).map((item) => item.id));
  }, [list, save]);
  const place = useCallback((id, to) => {
    const order = placed(list, id, to);
    if (order.every((other, i) => other === list[i].id)) return;
    save(order, list.filter((item) => item.hidden).map((item) => item.id));
  }, [list, save]);
  const setHidden = useCallback((id, hide) => {
    const hidden = new Set(list.filter((item) => item.hidden).map((item) => item.id));
    if (hide) {
      if (list.length - hidden.size <= 1) return;
      hidden.add(id);
    } else {
      hidden.delete(id);
    }
    save(list.map((item) => item.id), [...hidden]);
  }, [list, save]);
  const reset = useCallback(() => write(scope, undefined), [scope]);
  // Another device's arrangement, taken here (useSentLayouts below).
  const adopt = useCallback((order, hidden) => save(order, hidden), [save]);

  return { scope, all: list, shown, move, place, setHidden, reset, adopt, changed: stored !== undefined };
}

/*
 * Sending an arrangement to the other devices (2026-11-02: "a Mac
 * layout separate from the phone's", and a way to copy one to the others).
 * Each device keeps its own, as above; "Send to my other devices" keeps a
 * copy on the server (`/api/prefs/layouts`, core/prefs.py) named for the
 * device that sent it, and every other device's Arrange sheet offers it. It
 * never replaces an arrangement by itself.
 */
const prefs = clientFor('prefs');
const sentListeners = new Set();
let sent = {};
let sentAsked = false;

function subscribeSent(fn) {
  sentListeners.add(fn);
  return () => sentListeners.delete(fn);
}

const readSent = () => sent;

function keepSent(next) {
  sent = next;
  for (const fn of sentListeners) fn();
}

/** For tests: forget what the server said. */
export function resetSentLayouts() {
  sent = {};
  sentAsked = false;
  for (const fn of sentListeners) fn();
}

/** The same order, and the same ones hidden. */
export function sameLayout(list, layout) {
  if (!layout) return false;
  const ids = list.map((item) => item.id);
  const hidden = list.filter((item) => item.hidden).map((item) => item.id).sort();
  const theirs = arranged(list, layout);
  return JSON.stringify(theirs.map((item) => item.id)) === JSON.stringify(ids)
    && JSON.stringify(theirs.filter((item) => item.hidden).map((item) => item.id).sort()) === JSON.stringify(hidden);
}

/** { sent, send() } for one arrangement: what another device sent, and sending this one. */
export function useSentLayout(arrangement) {
  const all = useSyncExternalStore(subscribeSent, readSent, readSent);
  const { scope } = arrangement;

  useEffect(() => {
    if (sentAsked) return;
    sentAsked = true;
    // No saved copy: an offer from another device is not worth calling the screen an old one (status.js).
    prefs.get('/layouts', { keep: false })
      .then(({ layouts }) => keepSent(layouts && typeof layouts === 'object' ? layouts : {}))
      .catch(() => { sentAsked = false; });
  }, []);

  const send = useCallback(async () => {
    const order = arrangement.all.map((item) => item.id);
    const hidden = arrangement.all.filter((item) => item.hidden).map((item) => item.id);
    const { layout } = await prefs.put(`/layouts/${scope}`, { order, hidden });
    keepSent({ ...readSent(), [scope]: layout });
    return layout;
  }, [arrangement.all, scope]);

  return { sent: all[scope] || null, send };
}
