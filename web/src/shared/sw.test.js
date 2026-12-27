/**
 * The service worker.
 *
 * Tested more carefully than its size suggests, because it is the one piece of
 * this app that can break it *permanently*: it sits in front of every request,
 * it survives a deploy, and a bad one keeps serving a broken page long after
 * the fix has shipped. The bugs worth guarding against are all of the form
 * "served something it should not have" rather than "failed to serve".
 *
 * The real file is loaded and run against stubbed worker globals rather than
 * reimplemented here — a test that restates the logic would agree with itself
 * while the shipped file did something else.
 */

import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const SOURCE = fs.readFileSync(
  path.join(path.dirname(fileURLToPath(import.meta.url)), '../../public/sw.js'),
  'utf8',
);

const ORIGIN = 'https://app.test';

function reply(body, { ok = true, status = 200, type = 'basic', contentType = 'text/html' } = {}) {
  const headers = { get: (name) => (name.toLowerCase() === 'content-type' ? contentType : null) };
  const response = { body, ok, status, type, headers, text: async () => String(body) };
  response.clone = () => ({ ...response, clone: response.clone });
  return response;
}

function load() {
  const listeners = {};
  const store = new Map();

  const cacheFor = (name) => {
    if (!store.has(name)) store.set(name, new Map());
    return store.get(name);
  };
  // Resolved against the origin, the way the real Cache API does: the worker
  // stores a request for `https://app.test/` and later looks it up as '/'.
  // A stub that compared the raw strings would fail a lookup that works in a
  // browser, and the "fix" would have been to change the worker.
  const keyOf = (request) =>
    new URL((request && request.url) || String(request), ORIGIN).toString();

  const caches = {
    open: async (name) => {
      const entries = cacheFor(name);
      return {
        addAll: async (requests) => {
          requests.forEach((r) => entries.set(keyOf(r), reply('precached')));
        },
        put: async (request, response) => entries.set(keyOf(request), response),
        match: async (request) => entries.get(keyOf(request)),
        keys: async () => [...entries.keys()].map((url) => ({ url })),
        delete: async (request) => entries.delete(keyOf(request)),
      };
    },
    match: async (request) => {
      for (const entries of store.values()) {
        const hit = entries.get(keyOf(request));
        if (hit) return hit;
      }
      return undefined;
    },
    keys: async () => [...store.keys()],
    delete: async (name) => store.delete(name),
  };

  const self = {
    addEventListener: (type, handler) => { listeners[type] = handler; },
    skipWaiting: vi.fn(async () => {}),
    clients: { claim: vi.fn(async () => {}) },
    location: { origin: ORIGIN },
  };

  const fetchMock = vi.fn(async () => reply('from network'));
  const RequestStub = function Request(url, init) {
    return { url: String(url), method: 'GET', mode: 'no-cors', ...init };
  };
  const ResponseStub = { error: () => reply('error', { ok: false, status: 0 }) };

  new Function('self', 'caches', 'fetch', 'Request', 'Response', 'URL', SOURCE)(
    self, caches, fetchMock, RequestStub, ResponseStub, URL,
  );

  return { listeners, store, caches, fetchMock, self };
}

/** Drive the fetch handler and return what it decided to respond with. */
async function handle(worker, request) {
  let responded;
  const waits = [];
  const event = { request, respondWith: (value) => { responded = value; }, waitUntil: (p) => waits.push(p) };
  worker.listeners.fetch(event);
  const answer = responded === undefined ? undefined : await responded;
  await Promise.all(waits);
  return answer;
}

const get = (url, over = {}) => ({ url: `${ORIGIN}${url}`, method: 'GET', mode: 'cors', ...over });

describe('what it refuses to touch', () => {
  it('lets every non-GET through to the network untouched', async () => {
    /* Replaying a POST, PUT or DELETE from a cache would be inventing an
       outcome — the write either reached the server or it did not. */
    const worker = load();
    for (const method of ['POST', 'PUT', 'DELETE', 'PATCH']) {
      expect(await handle(worker, get('/api/schedules/x', { method }))).toBeUndefined();
    }
  });

  it('lets cross-origin requests through untouched', async () => {
    const worker = load();
    const outside = { url: 'https://elsewhere.test/thing.js', method: 'GET', mode: 'cors' };
    expect(await handle(worker, outside)).toBeUndefined();
  });
});

describe('what it is willing to remember', () => {
  it('never caches a response the server refused', async () => {
    /* The access gate answers 403 to anything without an Access token. A
       worker that stored one would replay it as though it were the answer,
       and the app would look logged out until someone cleared site data. */
    const worker = load();
    worker.fetchMock.mockResolvedValue(reply('forbidden', { ok: false, status: 403 }));
    await handle(worker, get('/manifest.webmanifest'));

    worker.fetchMock.mockRejectedValue(new Error('offline'));
    await expect(handle(worker, get('/manifest.webmanifest'))).rejects.toThrow();
  });

  it('never caches an opaque cross-origin response', async () => {
    const worker = load();
    worker.fetchMock.mockResolvedValue(reply('?', { ok: true, type: 'opaque' }));
    await handle(worker, get('/icon-192.png'));

    worker.fetchMock.mockRejectedValue(new Error('offline'));
    await expect(handle(worker, get('/icon-192.png'))).rejects.toThrow();
  });
});

describe('how it answers', () => {
  let worker;
  beforeEach(() => { worker = load(); });

  it('never answers the API: the app keeps its own copy of the data', async () => {
    /* Phase 2.4 moved offline reads into IndexedDB (src/shared/store). A worker
       answering /api as well would put a second, older copy in front of it. */
    expect(await handle(worker, get('/api/kitchen/recipes'))).toBeUndefined();
    expect(worker.fetchMock).not.toHaveBeenCalled();
  });

  it('never keeps an API document opened as a page (a tailored résumé, a PDF)', async () => {
    /* The navigation rule used to run first, so /api opened in its own tab
       was cached with no expiry (sweep, 2026-11-05). */
    expect(await handle(worker, get('/api/career/tailored/7.pdf', { mode: 'navigate' }))).toBeUndefined();
    expect(worker.fetchMock).not.toHaveBeenCalled();
    expect([...(worker.store.get('shell-v4') || new Map()).keys()].some((k) => String(k).includes('/api/'))).toBe(false);
  });

  it('prefers the network even when it has a cached copy', async () => {
    /* Network-first everywhere except hashed assets is the deliberate trade:
       it gives up the usual speed win so the worker can never serve something
       stale while the network is up. `index.html` names the hashed bundle, and
       a worker that pins it is "the deploy did not arrive" with a cache in
       front of it — the hardest version to diagnose. */
    worker.fetchMock.mockResolvedValue(reply('first'));
    await handle(worker, get('/manifest.webmanifest'));
    worker.fetchMock.mockResolvedValue(reply('second'));
    expect((await handle(worker, get('/manifest.webmanifest'))).body).toBe('second');
  });

  it('serves hashed assets from cache without asking', async () => {
    worker.fetchMock.mockResolvedValue(reply('bundle'));
    await handle(worker, get('/assets/index-abc123.js'));
    const before = worker.fetchMock.mock.calls.length;

    expect((await handle(worker, get('/assets/index-abc123.js'))).body).toBe('bundle');
    // The name changes when the content does, so a hit cannot be the wrong file.
    expect(worker.fetchMock.mock.calls.length).toBe(before);
  });

  it('falls back to the shell for a reload on a client-side route', async () => {
    /* `/dining` has no file behind it, and the shell is cached under '/'. */
    worker.fetchMock.mockResolvedValue(reply('shell'));
    await handle(worker, get('/', { mode: 'navigate' }));

    worker.fetchMock.mockRejectedValue(new Error('offline'));
    const offline = await handle(worker, get('/dining', { mode: 'navigate' }));
    expect(offline.body).toBe('shell');
  });

  it('shows what the network said for a navigation, even a refusal', async () => {
    /* Only a network failure falls back. A sign-in page or a 403 the network
       returned is the truth about the session; the shell in its place would
       hide it. */
    worker.fetchMock.mockResolvedValue(reply('shell'));
    await handle(worker, get('/', { mode: 'navigate' }));
    worker.fetchMock.mockResolvedValue(reply('sign in', { ok: false, status: 403 }));
    expect((await handle(worker, get('/dining', { mode: 'navigate' }))).body).toBe('sign in');
  });

  it('never keeps the server’s own pages: an OAuth callback’s code and state, /whoami', async () => {
    // v3 kept each under its address until the next version (review, 2026-11-15).
    for (const page of ['/auth/google/callback?state=s&code=c', '/auth/gmail/callback?code=c', '/auth/my-calendar/start',
      '/whoami', '/livez', '/healthz']) {
      expect(await handle(worker, get(page, { mode: 'navigate' }))).toBeUndefined();
    }
    expect(worker.fetchMock).not.toHaveBeenCalled();
    expect(worker.store.get('shell-v4')?.size ?? 0).toBe(0);
  });

  it('keeps one shell, under /, whatever address a page was loaded at', async () => {
    // Each `?open=123` used to add a full copy of the shell, with no cap.
    worker.fetchMock.mockResolvedValue(reply('shell'));
    await handle(worker, get('/kitchen?open=123', { mode: 'navigate' }));
    await handle(worker, get('/kitchen?open=124', { mode: 'navigate' }));
    expect([...worker.store.get('shell-v4').keys()]).toEqual([`${ORIGIN}/`]);
    worker.fetchMock.mockRejectedValue(new Error('offline'));
    expect((await handle(worker, get('/kitchen?open=9', { mode: 'navigate' }))).body).toBe('shell');
  });

  it('never lets a tab opened on a file, or a redirected answer, become the shell', async () => {
    worker.fetchMock.mockResolvedValue(reply('shell'));
    await handle(worker, get('/', { mode: 'navigate' }));
    worker.fetchMock.mockResolvedValue(reply('png', { contentType: 'image/png' }));
    await handle(worker, get('/icon-192.png', { mode: 'navigate' }));
    worker.fetchMock.mockResolvedValue({ ...reply('sign in'), redirected: true });
    await handle(worker, get('/dining', { mode: 'navigate' }));
    worker.fetchMock.mockRejectedValue(new Error('offline'));
    expect((await handle(worker, get('/dining', { mode: 'navigate' }))).body).toBe('shell');
  });

  it('offline with no shell cached yet, fails as a browser would', async () => {
    // Before v2 this resolved to undefined: `caches.match('/') || …` is a
    // promise, so the `||` never ran and the browser got nothing at all.
    worker.fetchMock.mockRejectedValue(new Error('offline'));
    const answer = await handle(worker, get('/dining', { mode: 'navigate' }));
    expect(answer).toMatchObject({ body: 'error', ok: false });
  });
});

describe('a new build, kept whole or not at all (reviews, 2026-11-20 and 2026-12-24)', () => {
  /* /assets/* is cache-first and hashed, so every deploy added its chunks and nothing removed
     them; and then a deploy kept the new shell and threw the old sections away before the new
     ones had been fetched, so the first time underground after a deploy, no section opened. */
  const page = (entry, all) => `<html><meta name="superapp-assets" content="${all.join(' ')}"><script type="module" src="${entry}"></script></html>`;
  const cached = (worker) => [...(worker.store.get('shell-v4')?.keys() || [])]
    .map((url) => new URL(url).pathname).filter((p) => p.startsWith('/assets/')).sort();
  const shellText = async (worker) => worker.store.get('shell-v4').get(`${ORIGIN}/`).text();

  /** A server holding one build: its page, and its files (by name, their text). */
  function serve(worker, html, files, { missing = [] } = {}) {
    worker.fetchMock.mockImplementation(async (request) => {
      const path = new URL(request.url || request, ORIGIN).pathname;
      if (!path.startsWith('/assets/')) return reply(html);
      if (missing.includes(path) || !(path in files)) return reply('', { ok: false, status: 404 });
      return reply(files[path], { contentType: 'text/javascript' });
    });
  }
  const A = { '/assets/index-aaaaaaaa.js': 'a', '/assets/Trip-aaaaaaaa.js': 'trip a', '/assets/vendor-11111111.js': 'v' };
  const B = { '/assets/index-bbbbbbbb.js': 'b', '/assets/Trip-bbbbbbbb.js': 'import{x}from"./maps-bbbbbbbb.js";', '/assets/maps-bbbbbbbb.js': 'm',
    '/assets/vendor-11111111.js': 'v', '/assets/Career-bbbbbbbb.js': 'never opened here' };
  const pageA = page('/assets/index-aaaaaaaa.js', Object.keys(A));
  const pageB = page('/assets/index-bbbbbbbb.js', Object.keys(B));

  async function openA(worker) {
    serve(worker, pageA, A);
    await handle(worker, get('/', { mode: 'navigate' }));
    for (const name of Object.keys(A)) await handle(worker, get(name));
  }

  it('fetches the new version of every kept file, and what those import, before the old ones go', async () => {
    const worker = load();
    await openA(worker);
    serve(worker, pageB, B);
    await handle(worker, get('/', { mode: 'navigate' }));
    // Career was never opened on this device, so it is not fetched.
    expect(cached(worker)).toEqual(['/assets/Trip-bbbbbbbb.js', '/assets/index-bbbbbbbb.js', '/assets/maps-bbbbbbbb.js', '/assets/vendor-11111111.js']);
    expect(await shellText(worker)).toBe(pageB);
  });

  it('keeps the old build, shell and all, when one of the new files cannot be fetched', async () => {
    const worker = load();
    await openA(worker);
    serve(worker, pageB, B, { missing: ['/assets/Trip-bbbbbbbb.js'] });
    expect((await handle(worker, get('/', { mode: 'navigate' }))).body).toBe(pageB);      // the page itself is the new one
    expect(await shellText(worker)).toBe(pageA);
    for (const name of Object.keys(A)) expect(cached(worker)).toContain(name);
    // Offline now: the last build, whole.
    worker.fetchMock.mockRejectedValue(new Error('offline'));
    expect((await handle(worker, get('/trip', { mode: 'navigate' }))).body).toBe(pageA);
    expect((await handle(worker, get('/assets/Trip-aaaaaaaa.js'))).body).toBe('trip a');
  });

  it('the same build loaded again keeps every asset', async () => {
    const worker = load();
    await openA(worker);
    await handle(worker, get('/', { mode: 'navigate' }));
    expect(cached(worker)).toEqual(Object.keys(A).sort());
  });

  it('a page that is not the shell prunes nothing', async () => {
    const worker = load();
    await openA(worker);
    worker.fetchMock.mockImplementation(async () => reply('sign in', { ok: false, status: 403 }));
    await handle(worker, get('/dining', { mode: 'navigate' }));
    expect(cached(worker)).toEqual(Object.keys(A).sort());
  });
});

describe('a server that is not there (review, 2026-12-24)', () => {
  const opened = async () => {
    const worker = load();
    worker.fetchMock.mockResolvedValue(reply('shell'));
    await handle(worker, get('/', { mode: 'navigate' }));
    return worker;
  };

  it('Cloudflare’s own error page gives way to the kept shell; the app’s 500 does not', async () => {
    const worker = await opened();
    worker.fetchMock.mockResolvedValue(reply('Web server is down', { ok: false, status: 521 }));
    expect((await handle(worker, get('/trip', { mode: 'navigate' }))).body).toBe('shell');
    worker.fetchMock.mockResolvedValue(reply('broken', { ok: false, status: 500 }));
    expect((await handle(worker, get('/trip', { mode: 'navigate' }))).body).toBe('broken');
  });

  it('a page load that hangs shows the kept shell after four seconds', async () => {
    const worker = await opened();
    vi.useFakeTimers();
    try {
      worker.fetchMock.mockImplementation(() => new Promise(() => {}));
      let answer;
      worker.listeners.fetch({ request: get('/trip', { mode: 'navigate' }), waitUntil: () => {},
        respondWith: (p) => { p.then((r) => { answer = r; }); } });
      await vi.advanceTimersByTimeAsync(3900);
      expect(answer).toBeUndefined();
      await vi.advanceTimersByTimeAsync(200);
      expect(answer.body).toBe('shell');
    } finally { vi.useRealTimers(); }
  });

  it('never answers the app’s question about the newest build from the cache', async () => {
    const worker = await opened();
    expect(await handle(worker, get('/index.html'))).toBeUndefined();
  });
});

describe('installing and taking over', () => {
  it('does not fail to install because one precached file is missing', async () => {
    /* A precache miss failing the install leaves the app with no worker at
       all, and nothing says so until someone goes offline and finds nothing. */
    const worker = load();
    worker.fetchMock.mockRejectedValue(new Error('gone'));
    const waits = [];
    worker.listeners.install({ waitUntil: (p) => waits.push(p) });
    await expect(Promise.all(waits)).resolves.toBeDefined();
    expect(worker.self.skipWaiting).toHaveBeenCalled();
  });

  it('deletes caches from older versions and claims open tabs', async () => {
    const worker = load();
    worker.store.set('shell-v0', new Map());
    worker.store.set('data-v1', new Map());
    worker.store.set('shell-v1', new Map());
    // v2 could hold /api documents opened as pages; v3 deletes it.
    worker.store.set('shell-v2', new Map());
    // v3 kept every page load under its own address, OAuth callbacks included; v4 deletes it.
    worker.store.set('shell-v3', new Map([[`${ORIGIN}/auth/google/callback?code=c&state=s`, reply('callback')]]));
    await worker.caches.open('shell-v4');

    const waits = [];
    worker.listeners.activate({ waitUntil: (p) => waits.push(p) });
    await Promise.all(waits);

    expect([...worker.store.keys()]).not.toContain('shell-v0');
    // v2 keeps no data cache: the API copy that v1 kept is removed.
    expect([...worker.store.keys()]).not.toContain('data-v1');
    expect([...worker.store.keys()]).not.toContain('shell-v1');
    expect([...worker.store.keys()]).not.toContain('shell-v2');
    expect([...worker.store.keys()]).not.toContain('shell-v3');
    expect([...worker.store.keys()]).toContain('shell-v4');
    expect(worker.self.clients.claim).toHaveBeenCalled();
  });
});

describe('push', () => {
  /* Safari revokes push permission from a site that receives a push and shows
   * nothing, so every push must end in a notification — including one whose
   * payload is not JSON. And a Mac Dock web app's notifications are silent
   * unless they say otherwise. */
  const pushWith = async (data) => {
    const worker = load();
    const shown = [];
    worker.self.registration = { showNotification: vi.fn(async (title, opts) => shown.push({ title, opts })) };
    const waits = [];
    worker.listeners.push({ data, waitUntil: (p) => waits.push(p) });
    await Promise.all(waits);
    return shown;
  };

  it('shows an audible notification for a normal push', async () => {
    const shown = await pushWith({ json: () => ({ title: 'Rezdôra opens at 10', body: 'Nov 6 for 2', url: '/dining', tag: 'drop' }) });
    expect(shown).toHaveLength(1);
    expect(shown[0].title).toBe('Rezdôra opens at 10');
    expect(shown[0].opts).toMatchObject({ silent: false, data: { url: '/dining' }, tag: 'drop' });
  });

  it('reads a Declarative Web Push message (iOS 18.4+) and opens its link in the app', async () => {
    const shown = await pushWith({ json: () => ({
      web_push: 8030,
      notification: { title: 'Timer done', body: 'Bake', navigate: 'https://app.test/kitchen#week', tag: 'timer-t1' },
      title: 'old title', body: 'old body', url: '/', tag: 'old',
    }) });
    expect(shown[0].title).toBe('Timer done');
    expect(shown[0].opts).toMatchObject({ body: 'Bake', tag: 'timer-t1', silent: false, data: { url: '/kitchen#week' } });
  });

  it('still shows something for a payload that is not JSON, or none at all', async () => {
    const text = await pushWith({ json: () => { throw new Error('nope'); }, text: () => 'plain words' });
    expect(text[0].opts.body).toBe('plain words');
    const empty = await pushWith(null);
    expect(empty).toHaveLength(1);
    expect(empty[0].title).toBe('Super App');
  });

  it('sets the Home Screen badge from the top-level app_badge, and clears it at 0', async () => {
    // Where core/push.py puts it and Safari 26 reads it (WebKit bug 293457),
    // in a declarative message and in a flat one.
    const shapes = [
      (badge) => ({ web_push: 8030, app_badge: badge, notification: { title: 'T', body: 'B', navigate: 'https://x/today' } }),
      (badge) => ({ title: 'T', body: 'B', url: '/today', app_badge: badge }),
    ];
    for (const shape of shapes) {
      for (const [badge, called] of [['4', 'set'], ['0', 'clear']]) {
        const worker = load();
        const setAppBadge = vi.fn(async () => {});
        const clearAppBadge = vi.fn(async () => {});
        worker.self.navigator = { setAppBadge, clearAppBadge };
        worker.self.registration = { showNotification: vi.fn(async () => {}) };
        const waits = [];
        worker.listeners.push({ data: { json: () => shape(badge) }, waitUntil: (p) => waits.push(p) });
        await Promise.all(waits);
        if (called === 'set') expect(setAppBadge).toHaveBeenCalledWith(4);
        else expect(clearAppBadge).toHaveBeenCalled();
      }
    }
  });

  it('still reads a badge nested in notification, from a server older than that', async () => {
    const worker = load();
    const setAppBadge = vi.fn(async () => {});
    worker.self.navigator = { setAppBadge, clearAppBadge: vi.fn(async () => {}) };
    worker.self.registration = { showNotification: vi.fn(async () => {}) };
    const waits = [];
    worker.listeners.push({
      data: { json: () => ({ web_push: 8030, notification: { title: 'T', body: 'B', navigate: 'https://x/today', app_badge: '2' } }) },
      waitUntil: (p) => waits.push(p),
    });
    await Promise.all(waits);
    expect(setAppBadge).toHaveBeenCalledWith(2);
  });

  it('a flat message\'s url opens in this app, never on another site (review, 2026-11-20)', async () => {
    const here = await pushWith({ json: () => ({ title: 'T', body: 'B', url: `${ORIGIN}/x?y=1#z` }) });
    expect(here[0].opts.data.url).toBe('/x?y=1#z');
    const elsewhere = await pushWith({ json: () => ({ title: 'T', body: 'B', url: 'https://elsewhere.test/x?y=1#z' }) });
    expect(elsewhere[0].opts.data.url).toBe('/');
  });

  it('a path that starts with two slashes is never another host (second review, 2026-11-20)', async () => {
    // Each resolved against this origin, the way notificationclick does.
    const links = {
      '//evil.test/x': '/',
      '/\\evil.test/x': '/',
      'https://elsewhere.test//evil.test/x': '/',
      [`${ORIGIN}//evil.test/x?a=1`]: '/evil.test/x?a=1',
      [`${ORIGIN}/\\evil.test`]: '/evil.test',
      'javascript:alert(1)': '/',
      '/dining#drops': '/dining#drops',
    };
    for (const [link, path] of Object.entries(links)) {
      const shown = await pushWith({ json: () => ({ title: 'T', body: 'B', url: link }) });
      expect([link, shown[0].opts.data.url]).toEqual([link, path]);
      expect(new URL(shown[0].opts.data.url, ORIGIN).origin).toBe(ORIGIN);
    }
  });

  it('a declarative navigate on another origin keeps the flat url', async () => {
    const shown = await pushWith({ json: () => ({
      web_push: 8030, url: '/kitchen',
      notification: { title: 'T', body: 'B', navigate: 'https://elsewhere.test/phish' },
    }) });
    expect(shown[0].opts.data.url).toBe('/kitchen');
  });

  it('a tap goes to this origin, whatever url the notification carries', async () => {
    const worker = load();
    const openWindow = vi.fn(async () => {});
    worker.self.clients.matchAll = vi.fn(async () => []);
    worker.self.clients.openWindow = openWindow;
    const waits = [];
    worker.listeners.notificationclick({
      notification: { close: () => {}, data: { url: 'https://elsewhere.test/phish?a=1' } },
      waitUntil: (p) => waits.push(p),
    });
    await Promise.all(waits);
    expect(openWindow).toHaveBeenCalledWith(`${ORIGIN}/`);
  });
});
