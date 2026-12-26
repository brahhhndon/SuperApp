import React from 'react';
import { createRoot } from 'react-dom/client';
import { BrowserRouter } from 'react-router';
import App, { resolveStartBeforeRender } from './App.jsx';
import Boundary from './shared/Boundary.jsx';
import { installUpdateReload, watchForUpdate } from './shared/updateReload.js';
import { restoreCopies, stopSaving } from './shared/store/copies.js';
import { isPartner, keepAskingWho, resolveViewer } from './shared/viewer.js';
// The generated color scales first: tokens.css names steps of them.
import './shared/palette.css';
import './shared/tokens.css';
import './shared/button.css';
import { installKeyboard } from './shared/keyboard.js';
import { installPress } from './shared/press.js';
import { installOpener } from './shared/opener.js';

// Offline reads. Registered only in a real build: a worker in front of the dev
// server intercepts the module graph and hot reload, and the resulting
// staleness looks like a bug in whatever you were editing.
//
// Failure is deliberately quiet. The app works without a worker — that is the
// whole of what it adds — so an unsupported browser, a private window, or a
// page served over plain HTTP should cost nothing but the offline reads.
// `isSecureContext` as well as PROD: a service worker is only allowed over
// HTTPS or localhost, so reaching this app at `http://192.168.x.x:8090` — which
// works and is a reasonable thing to do on the LAN — makes registration fail
// and the *browser* log an error on every page load. Ours is already silent;
// that one is not suppressible, and it is noise about a feature that cannot
// work there rather than a fault.
if (import.meta.env.PROD && window.isSecureContext && 'serviceWorker' in navigator) {
  window.addEventListener('load', () => {
    navigator.serviceWorker.register('/sw.js').catch(() => {});
  });
}

// Native feel (DESIGN.md §7): the app draws its own pressed state, and knows
// where the on-screen keyboard is. Both are one listener on the document.
installPress();
installKeyboard();
// What was pressed last, so a sheet can hand focus back to it (opener.js). From the start, not
// with the sheet's own code, which arrives after the press that first opens one.
installOpener();
// Section colors chosen on another device (accents.js). This device painted
// its own copy before the first frame (index.html); the server's is read once
// the first screen is up, and again whenever the app comes back to the front.
const syncColors = () => import('./shared/accents.js').then((m) => m.syncAccents()).catch(() => {});
window.addEventListener('load', () => setTimeout(syncColors, 1500));
document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible') syncColors(); });
// How fast the app is on this device (/vitals). Production only: a dev server
// is slower in ways that mean nothing.
// Loaded once the page has loaded and gone idle, so none of it competes with
// the first screen: as its own early request it cost Trip a round trip of LCP
// in Lighthouse. Its observers are buffered, so nothing is missed.
if (import.meta.env.PROD && !isPartner()) {
  const vitals = () => import('./shared/vitals.js').then((v) => v.startVitals()).catch(() => {});
  const idle = () => (window.requestIdleCallback
    ? window.requestIdleCallback(vitals, { timeout: 6000 })
    : setTimeout(vitals, 3000));
  if (document.readyState === 'complete') idle();
  else window.addEventListener('load', idle, { once: true });
}

// The mirror and its catch-up (TanStack Query, sync.js) start a few seconds
// after the page has loaded. Not "when idle": on a fast machine that is at
// once, before a screen's own data, and Lighthouse's slow-phone simulation
// counted the extra script and requests against the largest paint — 0.45 s
// on the trip (2026-10-22). Nothing on screen waits for them.
export const SYNC_AFTER_LOAD_MS = 4000;
const afterLoad = (fn) => {
  const later = () => setTimeout(fn, SYNC_AFTER_LOAD_MS);
  if (document.readyState === 'complete') later();
  else window.addEventListener('load', later, { once: true });
};
// Nothing is drawn, and nothing of a person's is read, until the server has said who is
// looking (shared/viewer.js): the modules above were evaluated under the person this device
// last had, so a different person reloads the page rather than ever drawing from that guess.
// The server's answer is usually in already: index.html asked for it as the page loaded.
function start() {
  // The device's copy of each screen's reads (phase 2.4) is read beside the
  // first render, not before it: no screen draws from it, and a request the
  // network cannot answer waits for it (api.js).
  restoreCopies();
  afterLoad(() => { import('./shared/store/sync.js').then((sync) => sync.startSync()).catch(() => {}); });
  // This phone's push subscription, told to the server again once a day (push.js resync).
  afterLoad(() => { import('./shared/push.js').then((push) => push.resync()).catch(() => {}); });

  // A section's code gone after a deploy: reload once for the new build.
  installUpdateReload();
  // And offered, when the app comes back to the front and the server has a newer one.
  watchForUpdate();
  resolveStartBeforeRender();
  createRoot(document.getElementById('root')).render(
    <React.StrictMode>
      {/* No future flags: this is React Router 8, where the behaviors they
          opted into are simply how it works. Taking them early on v6 and v7 is
          what made each upgrade a version bump rather than a migration. The
          data layer's hooks take their query client directly, so no provider. */}
      {/* The last resort: an error in the frame itself. Screens have their own,
          inside the shell, which keeps the frame (Boundary.jsx). */}
      <Boundary whole>
        <BrowserRouter>
          <App />
        </BrowserRouter>
      </Boundary>
    </React.StrictMode>,
  );
}

resolveViewer()
  .then((viewer) => {
    if (viewer.switched) { globalThis.location.reload(); return; }
    start();
    // No answer in time (offline): the device's last stands, and a later answer settles it.
    if (!viewer.known) keepAskingWho({ beforeReload: stopSaving });
  })
  .catch(start);
