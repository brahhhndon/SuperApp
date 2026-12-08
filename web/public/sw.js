/* The app's shell offline, and nothing cleverer than that.
 *
 * A service worker is the one piece of this app that can break it permanently:
 * it sits in front of every request, it survives a deploy, and a bad one keeps
 * serving a broken page long after the fix has shipped. So the strategy here is
 * deliberately the timid one.
 *
 *   navigation      network first; the cached shell only if the network fails
 *   /assets/*       cache first — content-hashed, so a hit is always correct
 *   /api/*          never touched: the app keeps its own copy of the data in
 *                   IndexedDB (src/shared/data, phase 2.4), and a worker
 *                   answering /api would put a second, older copy in front
 *                   of it — and could replay a page as an API answer
 *   everything else network first, cache as a fallback
 *
 * Network first everywhere except immutable assets means the worker can never
 * serve something stale while the network is up. It buys exactly one thing —
 * the app opens and shows its last known data with no connection — and gives up
 * the usual service-worker speed win to do it. That is the right trade for a
 * tool you actually depend on: `index.html` names the hashed bundle, and a
 * worker that pins it is the "the deploy did not arrive" bug with a cache in
 * front of it, which is the hardest version to diagnose.
 *
 * v2 (phase 2.4) stopped caching /api; the old data cache is deleted when it
 * activates.
 *
 * v3 (Nov 5 sweep): /api was still cached when opened as a page (a Career
 * tailored document or PDF, the Date Night .ics), because the navigation rule
 * ran first, and kept with no expiry. /api now passes through before any rule,
 * and v3's activate deletes v2's cache with those copies in it.
 *
 * v4 (review, 2026-11-15): every page load was kept under its own address, so an
 * OAuth callback (`/auth/google/callback?code=…&state=…`) and /whoami sat in the
 * cache until the next version, and each `?open=123` added another copy of the
 * shell. The server's own pages (/auth/*, /whoami, /livez, /healthz) now pass
 * through like /api, a page load is kept only as the one shell under '/', and
 * v4's activate deletes v3's cache with those copies in it.
 *
 * What is never cached:
 *   - anything that is not a GET
 *   - anything the server did not answer 200-299 to, so a 403 from the access
 *     gate is never stored and then replayed as though it were the answer
 *   - opaque cross-origin responses, which cannot be inspected to know either
 */

const VERSION = 'v4';
const SHELL = `shell-${VERSION}`;

// Enough to open the app with no connection. Deliberately short: the hashed
// bundle is not listed because its name changes every build, and it lands in
// the cache on first visit anyway.
const PRECACHE = ['/', '/manifest.webmanifest', '/icon-192.png', '/favicon-32.png', '/favicon.svg'];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches
      .open(SHELL)
      // `reload`, so installing does not populate the cache from whatever the
      // HTTP cache happens to be holding — which on an update is the previous
      // shell, the exact thing this is supposed to stop pinning.
      .then((cache) => cache.addAll(PRECACHE.map((url) => new Request(url, { cache: 'reload' }))))
      // A precache miss must not fail the install. One unreachable icon would
      // otherwise leave the app with no worker at all, and the failure is
      // invisible until someone goes offline and finds nothing there.
      .catch(() => {})
      .then(() => self.skipWaiting()),
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((names) =>
        Promise.all(names.filter((n) => n !== SHELL).map((n) => caches.delete(n))),
      )
      // Take over open tabs rather than waiting for every one to close. With
      // network-first there is no version-skew risk in doing so, and waiting
      // means the fix you just deployed is not in charge of the tab that
      // needed it.
      .then(() => self.clients.claim()),
  );
});

/** Store a response, if it is one we are willing to replay later. */
async function remember(cacheName, request, response) {
  if (!response || !response.ok || response.type === 'opaque') return;
  const cache = await caches.open(cacheName);
  await cache.put(request, response.clone());
}

async function networkFirst(request, cacheName) {
  try {
    const response = await fetch(request);
    await remember(cacheName, request, response);
    return response;
  } catch (err) {
    const cached = await caches.match(request);
    if (cached) return cached;
    throw err;
  }
}

/**
 * The server's own pages, not the app's: an OAuth callback carries a code and a
 * state in its address, and /whoami says who is signed in and how. Never kept,
 * never answered from the cache.
 */
const SERVER_PAGES = /^\/(auth\/|whoami$|livez$|healthz$)/;

/**
 * A page load. Network first; what it answers is kept once, as the shell under '/'
 * (every client route is the same index.html), never under its own address, and only
 * when it is a page: a tab opened on an icon must not become the shell.
 */
async function navigation(request, event) {
  try {
    // What the cache held before this load: the old shell, and the assets kept
    // under it. Read first, so an asset the new page fetches meanwhile is never
    // among those pruned.
    const before = await shellAndAssets();
    const response = await fetch(request);
    const type = (response && response.headers && response.headers.get && response.headers.get('Content-Type')) || '';
    // Not a redirected answer either: that is some other page (a sign-in), not the shell.
    if (type.includes('text/html') && !response.redirected) {
      const html = response.clone().text ? await response.clone().text().catch(() => null) : null;
      await remember(SHELL, '/', response);
      // Only a shell that was kept says which build is current: a 403 or a
      // sign-in page names no assets and must not empty the cache.
      const kept = response.ok && response.type !== 'opaque';
      const pruning = kept ? pruneAssets(before, html) : Promise.resolve();
      if (event && event.waitUntil) event.waitUntil(pruning);
      else await pruning;
    }
    return response;
  } catch (err) {
    const shell = await caches.match('/');
    return shell || Response.error();
  }
}

/* Old builds' assets (review, 2026-11-20). /assets/* is cached first and
 * content-hashed, so each deploy added its chunks beside the last one's and
 * nothing removed them until VERSION changed: a phone held every past Trip,
 * MapLibre and Date Night chunk it had opened, against the origin's quota,
 * and under pressure Safari evicts the whole origin, offline copies included.
 * When a page load brings a shell that names different assets from the one
 * kept, the build changed: the assets cached under the old one go, except
 * any the new shell names. The shell names the whole build, lazy chunks
 * included, in its `superapp-assets` meta tag (build/section-preload.js), so
 * an unchanged chunk survives a deploy (second review, 2026-11-20); a changed
 * one is cached again as it is opened. */
const ASSET = /\/assets\/[^"'\s)>]+/g;
const namedIn = (html) => new Set(String(html || '').match(ASSET) || []);

async function shellAndAssets() {
  try {
    const cache = await caches.open(SHELL);
    const shell = await cache.match('/');
    const html = shell && shell.text ? await shell.clone().text().catch(() => null) : null;
    const keys = cache.keys ? await cache.keys() : [];
    const assets = keys.filter((key) => new URL(key.url || key, self.location.origin).pathname.startsWith('/assets/'));
    return { html, assets };
  } catch (err) {
    return { html: null, assets: [] };
  }
}

async function pruneAssets(before, html) {
  if (before.html == null || html == null) return;   // nothing to compare: keep everything
  const was = namedIn(before.html);
  const now = namedIn(html);
  if (!now.size) return;   // a page that names no assets is not a build to keep to
  if (was.size === now.size && [...was].every((name) => now.has(name))) return;   // the same build
  try {
    const cache = await caches.open(SHELL);
    await Promise.all(before.assets
      .filter((key) => !now.has(new URL(key.url || key, self.location.origin).pathname))
      .map((key) => cache.delete(key)));
  } catch (err) {
    // A cache that cannot be pruned now is pruned at the next deploy.
  }
}

async function cacheFirst(request, cacheName) {
  const cached = await caches.match(request);
  if (cached) return cached;
  const response = await fetch(request);
  await remember(cacheName, request, response);
  return response;
}

self.addEventListener('fetch', (event) => {
  const { request } = event;

  // Not a GET: a POST, PUT or DELETE must reach the server or fail honestly.
  // Replaying one from a cache would be inventing an outcome.
  if (request.method !== 'GET') return;

  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;

  // The data layer's, not ours (see above), and checked before navigation: a
  // document opened from /api (a tailored résumé, a PDF) is personal and must
  // never land in this cache.
  if (url.pathname.startsWith('/api/')) return;
  if (SERVER_PAGES.test(url.pathname)) return;

  // A reload on /dining must land on the shell when offline, and the shell is
  // cached under '/' rather than under every client-side route.
  if (request.mode === 'navigate') {
    // Only when the network fails: an answer the network gave (a 403, an
    // Access sign-in page) is shown as it is, never swapped for the shell.
    event.respondWith(navigation(request, event));
    return;
  }

  if (url.pathname.startsWith('/assets/')) {
    // Content-hashed by the build and served immutable, so a cache hit cannot
    // be the wrong file — the name changes when the content does.
    event.respondWith(cacheFirst(request, SHELL));
    return;
  }

  event.respondWith(networkFirst(request, SHELL));
});


/* ── Push ────────────────────────────────────────────────────────────────────
 * The one thing an installed app can do that a tab cannot: hear from the
 * server while closed. The server (core/push.py) sends {title, body, url,
 * tag}; this shows it, and a tap opens the app at `url`, in the window that is
 * already open if there is one. A payload that is not JSON is shown as text
 * rather than dropped — a notification with odd words beats a silent one. */

/* Two shapes arrive. A Declarative Web Push message ({web_push: 8030,
 * notification: {title, body, navigate, tag}}, iOS 18.4+) is shown by the
 * phone itself if this never runs; when it does run, it draws the same
 * notification, with the icon and the sound stated. The older flat shape
 * ({title, body, url, tag}) rides along in every message, for a server or a
 * browser that predates the declarative one. */
/* A link on this origin, as a path, query and fragment, so a tap opens this
 * app and never another site; anything else opens the app at '/' (review,
 * 2026-11-20). The flat `url` was followed as given, an absolute address on
 * any origin included. A path that starts with two slashes (or a slash and a
 * backslash, which the parser reads as two) is another host when resolved
 * again: `https://app//evil.test/x` has the path `//evil.test/x`, and
 * notificationclick turned that into https://evil.test/x (second review,
 * 2026-11-20). So the leading slashes collapse to one, and the result is
 * resolved once more and must still be here. */
function inApp(link) {
  try {
    const here = self.location.origin;
    const at = new URL(link, here);
    if (at.origin !== here) return '/';
    const path = '/' + at.pathname.replace(/^\/+/, '') + at.search + at.hash;
    return new URL(path, here).origin === here ? path : '/';
  } catch (err) {
    return '/';
  }
}

function readPush(data) {
  const n = data && data.web_push === 8030 && data.notification ? data.notification : null;
  let url = inApp((data && data.url) || '/');
  if (n && n.navigate) {
    // An absolute address on this origin only: a relative one, or one
    // elsewhere, keeps the flat url.
    try {
      if (new URL(n.navigate).origin === self.location.origin) url = inApp(n.navigate);
    } catch (err) { /* keep url */ }
  }
  // The icon's count: top level, beside web_push, where WebKit reads it since
  // Safari 26 (bug 293457) and where core/push.py puts it; inside
  // `notification` from a server older than that.
  const raw = data && data.app_badge != null ? data.app_badge : (n ? n.app_badge : null);
  const badge = raw != null && /^\d+$/.test(String(raw)) ? Number(raw) : null;
  return {
    badge,
    title: (n && n.title) || (data && data.title) || 'Super App',
    body: (n && n.body) || (data && data.body) || '',
    tag: (n && n.tag) || (data && data.tag) || 'super-app',
    url,
  };
}

self.addEventListener('push', (event) => {
  let data = {};
  try {
    data = event.data ? event.data.json() : {};
  } catch (err) {
    data = { body: event.data ? event.data.text() : '' };
  }
  const msg = readPush(data);
  // The icon's count, as the server knew it when this left. The phone sets it
  // itself when it shows a declarative message on its own; here, where the
  // worker draws the notification, it is set the same way.
  const badge = msg.badge == null || !self.navigator || !self.navigator.setAppBadge ? Promise.resolve()
    : (msg.badge > 0 ? self.navigator.setAppBadge(msg.badge) : self.navigator.clearAppBadge()).catch(() => {});
  event.waitUntil(Promise.all([badge,
    self.registration.showNotification(msg.title, {
      body: msg.body,
      tag: msg.tag,
      renotify: Boolean(msg.tag),
      icon: '/icon-192.png',
      badge: '/icon-192.png',
      // Stated, not left to the default: a web app in the Mac Dock posts its
      // notifications silently unless told otherwise, and a release alarm that
      // makes no sound is one that gets missed (DESIGN.md §7).
      silent: false,
      data: { url: msg.url },
    }),
  ]));
});

self.addEventListener('notificationclick', (event) => {
  event.notification.close();
  const url = new URL(inApp((event.notification.data && event.notification.data.url) || '/'), self.location.origin).href;
  event.waitUntil(
    self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then((list) => {
      const open = list.find((c) => c.url && c.url.startsWith(self.location.origin));
      if (open) {
        return Promise.resolve(open.focus()).then((c) => ((c || open).navigate ? (c || open).navigate(url) : c));
      }
      return self.clients.openWindow(url);
    }),
  );
});
