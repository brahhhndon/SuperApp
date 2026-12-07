import { useSyncExternalStore } from 'react';
import { readPref, stampPref, writePref } from './prefs.js';
import { viewerStorage } from './viewer.js';

/**
 * The desktop sidebar's two pieces of state (Sidebar.jsx, DESIGN.md §5).
 *
 * **Open or collapsed, per device.** The same shape as the Display menu's
 * choices (prefs.js): the default (open) stored as absence, `collapsed`
 * stamped on `<html>` as `data-sidebar` so the stylesheet lays the page out
 * before React runs (`index.html` stamps it before first paint, as it does the
 * width). Per device on purpose, like folds and Arrange: a sidebar folded away
 * on the laptop should not fold the Mac's.
 *
 * **The current section's tabs.** The sidebar's second level is whatever the
 * section's own `SectionTabs` is showing — the same ids, labels, counts, order
 * and hidden tabs (Arrange), and the same handler — so the two can never
 * disagree, and a section that has no tabs (Today, NYC) or has not drawn them
 * yet (still loading, Money before a bank is connected) has no second level.
 * Only one section is open at a time, so one slot.
 */
export const SIDEBAR_KEY = 'super-app:sidebar';
export const SIDEBAR_STATES = ['open', 'collapsed'];
export const DEFAULT_SIDEBAR = 'open';

export const readSidebar = (storage) => readPref(SIDEBAR_KEY, SIDEBAR_STATES, DEFAULT_SIDEBAR, storage);
export const writeSidebar = (value, storage) => writePref(SIDEBAR_KEY, value, DEFAULT_SIDEBAR, storage);
export const applySidebar = (value, root) => stampPref('data-sidebar', value, DEFAULT_SIDEBAR, root);

const listeners = new Set();
let state = null;
let tabs = null;

function notify() {
  for (const fn of listeners) fn();
}

function subscribe(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

function readState() {
  if (state === null) state = { value: readSidebar(), moved: false };
  return state;
}

/**
 * Open or collapse it. `moved` is true only for a pointer's press: the list
 * then fades in (shell.css). A key press cuts, as every keyboard action does
 * (CLAUDE.md rule 5).
 */
export function setSidebar(value, { moved = false } = {}) {
  const next = SIDEBAR_STATES.includes(value) ? value : DEFAULT_SIDEBAR;
  state = { value: next, moved };
  writeSidebar(next);
  applySidebar(next);
  notify();
}

/** The animation has run: stop marking it, so a re-render does not run it again. */
export function settleSidebar() {
  if (!readState().moved) return;
  state = { ...state, moved: false };
  notify();
}

/** { value: 'open' | 'collapsed', moved } */
export function useSidebar() {
  return useSyncExternalStore(subscribe, readState, readState);
}

/**
 * A section's tabs, published by its SectionTabs. Returns a function that
 * withdraws them, which does nothing once another set has replaced them.
 */
export function publishTabs(entry) {
  tabs = entry;
  notify();
  return () => {
    if (tabs !== entry) return;
    tabs = null;
    notify();
  };
}

const readTabs = () => tabs;

/** { section, label, current, tabs: [{ id, label, count, href }], choose } or null. */
export function usePublishedTabs() {
  return useSyncExternalStore(subscribe, readTabs, () => null);
}

/** For tests: forget the stored choice and the published tabs. */
export function resetSidebar() {
  state = null;
  tabs = null;
  try { viewerStorage()?.removeItem(SIDEBAR_KEY); } catch { /* nothing stored */ }
  applySidebar(DEFAULT_SIDEBAR);
  notify();
}
