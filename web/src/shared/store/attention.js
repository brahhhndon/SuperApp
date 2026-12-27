import { useEffect, useSyncExternalStore } from 'react';
import { apiFetch } from '../api.js';

/**
 * Needs-you on the device (phase 2.7; docs/specs/needs-you.md).
 *
 * One list: what the server knows (`/api/attention`: sync conflicts, failed
 * edits, trip deadlines, table releases, failing jobs) and what only this
 * device knows (a cook timer that just ended), merged and sorted by level.
 * The bell, the Now banner and the app badge all read it; no section draws
 * an alert of its own.
 *
 * A small store of its own, not a TanStack query: the bell is in the frame
 * on every screen, and TanStack in the first download cost the largest paint
 * its budget (Lighthouse, 2026-10-22). It is never saved on the device — an
 * old Now item shown on the plane would be worse than none — and its first
 * read waits until the screen has drawn.
 */

export const LEVELS = ['now', 'today', 'fyi'];
const REFRESH_MS = 60 * 1000;
export const FIRST_READ_MS = import.meta.env.MODE === 'test' ? 0 : 2500;

let server = null;                 // the last /api/attention answer
let local = [];                    // device-only items
let failed = false;                // the last try got no answer, and none came before it
let undoable = null;               // the last action the server can undo: { text, undo }
let snapshot = { ...merge(null, []), failed, undoable };
let timer = null;
let first = null;
const listeners = new Set();

function publish() {
  snapshot = { ...merge(server, local), failed: failed && !server, undoable };
  listeners.forEach((fn) => fn());
}

// ── Items only this device knows ────────────────────────────────────────────

/** Raise (or replace) a device-only item, e.g. a cook timer that ended. */
export function raiseLocal(item) {
  local = [...local.filter((i) => i.id !== item.id), { actions: [], detail: '', ...item, local: true }];
  publish();
}

export function clearLocal(id) {
  if (!local.some((i) => i.id === id)) return;
  local = local.filter((i) => i.id !== id);
  publish();
}

// ── The list ────────────────────────────────────────────────────────────────

export function merge(answer, device) {
  const items = [...(answer?.items || []), ...device]
    .sort((a, b) => LEVELS.indexOf(a.level) - LEVELS.indexOf(b.level));
  const counts = Object.fromEntries(LEVELS.map((l) => [l, items.filter((i) => i.level === l).length]));
  // `loaded`: the server has answered once, so an empty list means nothing,
  // not "not asked yet" (Money's Needs you says "Nothing needs you" only then).
  return { items, counts, badge: counts.now, loaded: Boolean(answer) };
}

/** Ask the server again. Offline, the last answer stays. Never rejects. */
export async function refreshAttention() {
  try {
    const response = await apiFetch('/api/attention', {}, { keep: false });
    if (!response.ok) throw new Error(`${response.status}`);
    server = await response.json();
    failed = false;
    publish();
  } catch {
    // No answer: keep what this page already had, and say so if that is nothing.
    if (server || failed) return;
    failed = true;
    publish();
  }
}

function start() {
  if (first || timer) return;
  first = setTimeout(() => { first = null; refreshAttention(); }, FIRST_READ_MS);
  timer = setInterval(refreshAttention, REFRESH_MS);
}

function stop() {
  clearTimeout(first);
  clearInterval(timer);
  first = null;
  timer = null;
}

function subscribe(fn) {
  listeners.add(fn);
  start();
  return () => {
    listeners.delete(fn);
    if (!listeners.size) stop();
  };
}

/** The app badge is the number of Now items, and nothing else (needs-you.md). */
export function setBadge(count, nav = globalThis.navigator) {
  try {
    if (count > 0) nav?.setAppBadge?.(count)?.catch?.(() => {});
    else nav?.clearAppBadge?.()?.catch?.(() => {});
  } catch {
    // Not every browser has badges; the bell still counts.
  }
}

export function useAttention() {
  const merged = useSyncExternalStore(subscribe, () => snapshot, () => snapshot);
  useEffect(() => { setBadge(merged.badge); }, [merged.badge]);
  return merged;
}

async function post(payload) {
  const response = await apiFetch('/api/attention/act', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  const body = await response.json().catch(() => null);
  if (!response.ok) throw new Error((body && body.detail) || `${response.status}`);
  return body;
}

/**
 * Do an item's action. An `href` is a place to go (the caller navigates);
 * an `op` is done here, and the list replaced by the server's answer. When
 * the answer carries `undo` (Money's Count it as a bill, Count as one, the
 * subscription answers), it is kept as `undoable` for the Undo notice: the
 * item itself has left the list by then.
 */
export async function act(action) {
  const body = await post({ op: action.op, id: action.id, keep: action.keep });
  const result = body?.result;
  undoable = result && typeof result === 'object' && result.undo
    ? { text: result.said || 'Done', undo: result.undo }
    : null;
  if (body?.attention) server = body.attention;
  publish();
  return body;
}

/** Undo the last action that can be; the list comes back as it was. */
export async function undoLast() {
  const held = undoable;
  if (!held) return null;
  undoable = null;
  publish();
  try {
    const body = await post({ op: 'money-undo', undo: held.undo });
    if (body?.attention) server = body.attention;
    publish();
    return body;
  } catch (err) {
    undoable = held;
    publish();
    throw err;
  }
}

/** Let the Undo notice go without undoing. */
export function dropUndo() {
  if (!undoable) return;
  undoable = null;
  publish();
}

export const __testing = {
  reset() {
    stop();
    server = null;
    local = [];
    undoable = null;
    failed = false;
    snapshot = { ...merge(null, []), failed, undoable };
  },
};
