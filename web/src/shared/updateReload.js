/**
 * After a deploy, a copy of the app that was already open still asks for the
 * code files of the build it started with. Those are gone, so opening a
 * section fails with "Importing a module script failed" (seen in WebKit on
 * 2026-11-01). Vite announces it as `vite:preloadError`; reloading fetches
 * the new build.
 *
 * Once only: if the reload didn't help (the server is down, not updated),
 * the error goes on to the screen's own card (Boundary.jsx) instead of
 * reloading in a loop.
 *
 * Never over your work: with a sheet open or something typed, reloading would lose it,
 * so the banner offers "Update" instead (review, Dec 24 2026). The same offer appears
 * when the app comes back to the front and the server has a newer build: a phone keeps
 * the app open for days, and otherwise nothing said a deploy had arrived.
 */
import { useSyncExternalStore } from 'react';

export const RELOADED_KEY = 'super-app:reloaded-for-update';
const WINDOW_MS = 60 * 1000;

export function shouldReload(storage, now = Date.now()) {
  if (!storage) return false; // no way to tell a loop from a first try
  try {
    const saved = storage.getItem(RELOADED_KEY);
    if (saved !== null && now - Number(saved) < WINDOW_MS) return false;
    storage.setItem(RELOADED_KEY, String(now));
    return true;
  } catch {
    return false;
  }
}

let ready = false;
const listeners = new Set();
function setReady(value) {
  if (ready === value) return;
  ready = value;
  listeners.forEach((fn) => fn());
}
/** A newer build is on the server, for the shell's banner. */
export function useUpdateReady() {
  return useSyncExternalStore((fn) => { listeners.add(fn); return () => listeners.delete(fn); }, () => ready, () => ready);
}

/** Something a reload would lose: a sheet or dialog open, or a field being typed in. */
export function midTask(doc = globalThis.document) {
  if (!doc?.querySelector) return false;
  if (doc.querySelector('[role="dialog"], [role="alertdialog"], dialog[open]')) return true;
  const at = doc.activeElement;
  return Boolean(at?.matches?.('input, textarea, select, [contenteditable="true"]'));
}

export const CHECK_EVERY_MS = 10 * 60 * 1000;
const buildIn = (html) => /<meta[^>]*name="superapp-assets"[^>]*content="([^"]*)"/.exec(html || '')?.[1] ?? null;

/** Ask which build the server has, on coming back to the app, at most every ten minutes. */
export function watchForUpdate({ doc = globalThis.document, ask = (...a) => fetch(...a), now = () => Date.now() } = {}) {
  const mine = doc?.querySelector?.('meta[name="superapp-assets"]')?.getAttribute('content');
  if (!mine) return () => {};                 // a dev server names no build
  let last = now();
  const check = async () => {
    if (ready || doc.visibilityState !== 'visible' || now() - last < CHECK_EVERY_MS) return;
    last = now();
    try {
      const response = await ask('/index.html', { cache: 'no-store', credentials: 'same-origin' });
      const theirs = response.ok && !response.redirected ? buildIn(await response.text()) : null;
      if (theirs && theirs !== mine) setReady(true);
    } catch { /* offline: asked again next time */ }
  };
  doc.addEventListener('visibilitychange', check);
  return () => doc.removeEventListener('visibilitychange', check);
}

export const __testing = { reset() { ready = false; } };

export function installUpdateReload(win = globalThis.window) {
  if (!win?.addEventListener) return;
  // Leaving the page cancels any section code still loading, and a browser
  // may report that as a failed import; reloading then would cut off the
  // navigation that is starting. Gone is gone: let it go.
  let leaving = false;
  const leave = () => { leaving = true; };
  win.addEventListener('pagehide', leave);
  win.addEventListener('beforeunload', leave);
  win.addEventListener('vite:preloadError', (event) => {
    if (leaving) return;
    if (midTask(win.document)) { setReady(true); return; }
    if (!shouldReload(win.sessionStorage)) return;
    event.preventDefault();
    win.location.reload();
  });
}
