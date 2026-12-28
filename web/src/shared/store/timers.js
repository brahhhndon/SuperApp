import { useSyncExternalStore } from 'react';
import { apiFetch } from '../api.js';
import { now } from './clock.js';
import { viewerStorage } from '../viewer.js';

/**
 * Cook timers, for the whole app (docs/specs/recipe-box.md, "Cook mode").
 *
 * Named ("Simmer the pork", never "Timer 2"), several at once, and outliving
 * the step and the screen that started them: they live here, not in cook
 * mode, and the top-bar LivePill shows them on every screen.
 *
 * Each is kept as the moment it ends, not a count of ticks, because a phone
 * slows or stops a backgrounded page; it reads the app's one clock. Kept in
 * this device's storage, so a reload keeps them. Each running timer's end is
 * also sent to the server (core/cook_timers.py), which pushes when it
 * arrives: with the phone locked, that push is the only thing that rings.
 * The server call is a best effort; offline, the phone still counts.
 */

const KEY = 'superapp.timers.v1';
const listeners = new Set();

function read() {
  try {
    const raw = JSON.parse(viewerStorage()?.getItem(KEY) || '[]');
    return Array.isArray(raw) ? raw.filter((t) => t && typeof t.id === 'string') : [];
  } catch {
    return [];
  }
}

let timers = read();

function publish(next) {
  timers = next;
  try { viewerStorage()?.setItem(KEY, JSON.stringify(timers)); } catch { /* storage full or off */ }
  listeners.forEach((l) => l());
}

function subscribe(listener) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function useTimers() {
  return useSyncExternalStore(subscribe, () => timers, () => timers);
}

export function allTimers() {
  return timers;
}

/** Seconds left at `nowMs`: counted from the end while running, held while paused. */
export function remaining(timer, nowMs = now()) {
  if (timer.endsAt == null) return Math.max(0, timer.left ?? 0);
  return Math.max(0, Math.ceil((timer.endsAt - nowMs) / 1000));
}

// ── The server's push (best effort) ─────────────────────────────────────────

function arm(timer) {
  if (timer.endsAt == null) return;
  apiFetch(`/api/timers/${encodeURIComponent(timer.id)}`, {
    method: 'PUT', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name: timer.name, ends_at: timer.endsAt / 1000, url: timer.url || '/kitchen' }),
  }, { keep: false }).catch(() => { /* offline: the phone still counts */ });
}

function disarm(id) {
  apiFetch(`/api/timers/${encodeURIComponent(id)}`, { method: 'DELETE' }, { keep: false }).catch(() => {});
}

/** "20 min", "1 hr 10 min", "45 sec". */
export function shortLength(seconds) {
  if (seconds < 60) return `${seconds} sec`;
  const h = Math.floor(seconds / 3600);
  const m = Math.round((seconds % 3600) / 60);
  if (!h) return `${m} min`;
  return m ? `${h} hr ${m} min` : `${h} hr`;
}

// ── Changes ─────────────────────────────────────────────────────────────────

function change(id, fn) {
  let changed = null;
  publish(timers.map((t) => {
    if (t.id !== id) return t;
    changed = fn(t);
    return changed;
  }));
  return changed;
}

/**
 * Start a named timer. The same name and length from the same place, still running,
 * is that timer (a double tap), not a second. The same name at another length is
 * another timer: "Rest" for 5 minutes and later "Rest" for 20 are two, and the second
 * never started (review, Dec 24 2026). It says its length, so the tray tells them apart.
 */
export function startTimer({ name, seconds, url = '/kitchen', at = now() }) {
  const running = timers.filter((t) => !t.done && (t.base || t.name) === name);
  const same = running.find((t) => t.total === seconds && (t.url || '/kitchen') === url);
  if (same) return same.id;
  const id = `t${at.toString(36)}${Math.random().toString(36).slice(2, 6)}`;
  const shown = running.length ? `${name} (${shortLength(seconds)})` : name;
  const timer = { id, name: shown, base: name, url, total: seconds, endsAt: at + seconds * 1000, left: seconds, done: false };
  publish([...timers, timer]);
  arm(timer);
  return id;
}

export function pauseTimer(id, at = now()) {
  change(id, (t) => (t.endsAt == null ? t : { ...t, left: remaining(t, at), endsAt: null }));
  disarm(id);
}

export function resumeTimer(id, at = now()) {
  const t = change(id, (x) => (x.endsAt != null || x.done ? x : { ...x, endsAt: at + remaining(x, at) * 1000 }));
  if (t) arm(t);
}

/** "+1 min": a running timer ends a minute later; a finished one starts again with a minute. */
export function addMinute(id, at = now()) {
  const t = change(id, (x) => {
    if (x.done || remaining(x, at) === 0) return { ...x, done: false, endsAt: at + 60000, left: 60 };
    if (x.endsAt == null) return { ...x, left: remaining(x, at) + 60 };
    return { ...x, endsAt: x.endsAt + 60000 };
  });
  if (t) arm(t);
}

export function dismissTimer(id) {
  publish(timers.filter((t) => t.id !== id));
  disarm(id);
}

/** The phone saw it end (LivePill / CookMode): marked once, so it rings once. True if newly done. */
export function markDone(id) {
  let fresh = false;
  change(id, (t) => {
    if (t.done) return t;
    fresh = true;
    return { ...t, done: true, doneAt: t.endsAt ?? now(), endsAt: null, left: 0 };
  });
  return fresh;
}

export const __testing = {
  reset() { publish([]); },
  reload() { timers = read(); },
  KEY,
};
