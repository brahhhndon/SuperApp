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
 */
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
    if (leaving || !shouldReload(win.sessionStorage)) return;
    event.preventDefault();
    win.location.reload();
  });
}
