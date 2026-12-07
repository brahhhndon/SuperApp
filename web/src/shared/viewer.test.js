/**
 * Who is looking (2026-11-11): the owner's partner signs in too. The server says who
 * (GET /api/me); this module holds it, namespaces every key the app keeps in the
 * browser by person, and decides the sections.
 */
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join, relative, resolve } from 'node:path';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const OWNER_ME = { person: 'owner', email: 'him@example.com', owner_name: 'Robin',
  sections: ['today', 'dining', 'kitchen', 'city', 'trip', 'money', 'career'] };
const PARTNER_ME = { person: 'partner', email: 'her@example.com', owner_name: 'Robin',
  sections: ['today', 'dining', 'kitchen', 'city', 'trip', 'money'] };

let viewer;
/** A fresh page load: this device last had `person` (or nobody), then the module is imported. */
async function load(person = null, sections = null) {
  vi.resetModules();
  localStorage.clear();
  if (person) {
    localStorage.setItem('super-app:person', person);
    if (sections) localStorage.setItem('super-app:me', JSON.stringify({ sections, owner_name: 'Robin' }));
  }
  viewer = await import('./viewer.js');
}
beforeEach(() => load());
afterEach(() => { vi.restoreAllMocks(); vi.useRealTimers(); });

describe('the viewer before anyone has answered', () => {
  it('is the owner, with every section, so a test and the owner see what they always did', () => {
    const v = viewer.getViewer();
    expect(v.person).toBe('owner');
    expect(viewer.isPartner()).toBe(false);
    expect(viewer.canSee('career')).toBe(true);
    expect(viewer.viewerKey('super-app:theme')).toBe('super-app:theme');
  });
});

describe('before the server has answered', () => {
  it('is the person this device last had, with the sections that person had, from the first import', async () => {
    await load('partner', ['today', 'money']);
    expect(viewer.getViewer()).toMatchObject({ person: 'partner', known: false });
    expect(viewer.canSee('money')).toBe(true);
    expect(viewer.canSee('career')).toBe(false);
    expect(viewer.viewerKey('super-app:theme')).toBe('partner:super-app:theme');
  });

  it('is never shown Career when a partner’s last answer is missing', async () => {
    await load('partner');
    expect(viewer.canSee('career')).toBe(false);
    expect(viewer.canSee('trip')).toBe(true);
  });

  it('is the owner, with everything, when this device has had nobody (his devices before this existed)', async () => {
    await load();
    expect(viewer.getViewer()).toMatchObject({ person: 'owner', known: false });
    expect(viewer.canSee('career')).toBe(true);
  });
});

describe('resolving who is looking', () => {
  it('takes the server’s answer for the owner and remembers it on this device', async () => {
    const result = await viewer.resolveViewer({ fetchMe: async () => OWNER_ME });
    expect(result).toMatchObject({ person: 'owner', known: true, switched: false, ownerName: 'Robin' });
    expect(localStorage.getItem(viewer.PERSON_KEY)).toBe('owner');
    expect(viewer.canSee('career')).toBe(true);
  });

  it('takes the partner’s answer: no Career, and her own namespace', async () => {
    const result = await viewer.resolveViewer({ fetchMe: async () => ({ ...PARTNER_ME, owner_name: 'Sam' }) });
    // A different person from the one this page assumed: the caller reloads under her keys.
    expect(result).toMatchObject({ person: 'partner', known: true, ownerName: 'Sam', switched: true });
    expect(viewer.isPartner()).toBe(true);
    expect(viewer.canSee('career')).toBe(false);
    expect(viewer.canSee('money')).toBe(true);
    expect(viewer.viewerKey('super-app:theme')).toBe('partner:super-app:theme');
  });

  it('ignores a section id the app does not know, and a blank owner name keeps Owner', async () => {
    await viewer.resolveViewer({ fetchMe: async () => ({ ...PARTNER_ME, owner_name: '  ', sections: ['today', 'madeup'] }) });
    expect(viewer.getViewer().sections).toEqual(['today']);
    expect(viewer.getViewer().ownerName).toBe('Owner');
  });

  it('takes what to call the partner on his screen, Partner when blank', async () => {
    await viewer.resolveViewer({ fetchMe: async () => ({ ...OWNER_ME, partner_name: 'Alex' }) });
    expect(viewer.getViewer().partnerName).toBe('Alex');
    await viewer.resolveViewer({ fetchMe: async () => ({ ...OWNER_ME, partner_name: ' ' }) });
    expect(viewer.getViewer().partnerName).toBe('Partner');
  });

  it('does not take a service token (a widget) for a person', async () => {
    const result = await viewer.resolveViewer({ fetchMe: async () => ({ person: 'widget', sections: [] }) });
    expect(result).toMatchObject({ known: false, person: 'owner', switched: false });
    expect(localStorage.getItem(viewer.PERSON_KEY)).toBeNull();
  });

  it('falls back to this device’s last answer when the server cannot be reached', async () => {
    await viewer.resolveViewer({ fetchMe: async () => PARTNER_ME });
    vi.resetModules();                                     // the next page load: she is remembered
    viewer = await import('./viewer.js');
    const result = await viewer.resolveViewer({ fetchMe: async () => { throw new Error('offline'); } });
    expect(result).toMatchObject({ person: 'partner', known: false, switched: false });
    expect(viewer.canSee('career')).toBe(false);
  });

  it('offline, answers nothing slow for longer than the wait', async () => {
    vi.useFakeTimers();
    vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(false);
    const pending = viewer.resolveViewer({ fetchMe: () => new Promise(() => {}), timeoutMs: 500 });
    await vi.advanceTimersByTimeAsync(600);
    expect(await pending).toMatchObject({ person: 'owner', known: false, switched: false });
  });

  it('online, waits for a slow answer rather than drawing the last person’s screen', async () => {
    // Giving up at 2.5 s drew the owner's Career and searches for the partner until the
    // answer reloaded the page (review, 2026-11-15).
    vi.useFakeTimers();
    vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(true);
    const slow = new Promise((resolve) => { setTimeout(() => resolve(PARTNER_ME), 4000); });
    const pending = viewer.resolveViewer({ fetchMe: () => slow, timeoutMs: 2500 });
    await vi.advanceTimersByTimeAsync(4100);
    expect(await pending).toMatchObject({ person: 'partner', known: true, switched: true });
  });

  it('online, still stops waiting at the longer cap if nothing ever answers', async () => {
    vi.useFakeTimers();
    vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(true);
    const pending = viewer.resolveViewer({ fetchMe: () => new Promise(() => {}), timeoutMs: 500, patienceMs: 3000 });
    await vi.advanceTimersByTimeAsync(3100);
    expect(await pending).toMatchObject({ person: 'owner', known: false, switched: false });
  });

  it('reloads when the same person’s sections changed, since the shell read the old list', async () => {
    await load('partner', ['today', 'dining']);
    const result = await viewer.resolveViewer({ fetchMe: async () => PARTNER_ME });
    expect(result).toMatchObject({ person: 'partner', switched: true });
    // The next load reads the new list, so it does not reload again.
    vi.resetModules();
    viewer = await import('./viewer.js');
    expect((await viewer.resolveViewer({ fetchMe: async () => PARTNER_ME })).switched).toBe(false);
  });

  it('keeps what it assumed when there is no answer and nothing remembered, and says it is not sure', async () => {
    // Nothing is drawn from the guess: main.jsx draws only after this, and a late answer settles it.
    const result = await viewer.resolveViewer({ fetchMe: async () => null });
    expect(result).toMatchObject({ person: 'owner', known: false, switched: false });
    expect(localStorage.getItem(viewer.PERSON_KEY)).toBeNull();
  });
});

/** A stand-in for IndexedDB's `keyval-store`, recording the keys deleted from it. */
function fakeIndexedDB({ blocked = false, exists = true } = {}) {
  const seen = { deleted: [], opened: 0, aborted: false };
  const store = { delete: (key) => { seen.deleted.push(key); } };
  const db = {
    objectStoreNames: { contains: () => true },
    close() {},
    transaction: () => {
      const tx = { objectStore: () => store };
      setTimeout(() => tx.oncomplete?.(), 0);
      return tx;
    },
  };
  globalThis.indexedDB = {
    open: () => {
      seen.opened += 1;
      const request = { result: db, transaction: { abort: () => { seen.aborted = true; setTimeout(() => request.onerror?.(), 0); } } };
      if (blocked) return request;                              // never answers
      setTimeout(() => (exists ? request.onsuccess?.() : request.onupgradeneeded?.()), 0);
      return request;
    },
  };
  return seen;
}

describe('a sign-in change on one device', () => {
  const realIndexedDB = globalThis.indexedDB;
  afterEach(() => { globalThis.indexedDB = realIndexedDB; });

  it('says so, and deletes the departing person’s saved copies of the server’s answers', async () => {
    const seen = fakeIndexedDB();
    await load('owner');
    const result = await viewer.resolveViewer({ fetchMe: async () => PARTNER_ME });
    expect(result.switched).toBe(true);
    // His copies (the owner's keys carry no prefix) are gone before hers are ever read.
    expect(seen.deleted.sort()).toEqual(['superapp-copies', 'superapp-data']);
    expect(localStorage.getItem(viewer.PERSON_KEY)).toBe('partner');
  });

  it('does not touch IndexedDB when it is the same person', async () => {
    const seen = fakeIndexedDB();
    await load('partner', PARTNER_ME.sections);
    expect((await viewer.resolveViewer({ fetchMe: async () => PARTNER_ME })).switched).toBe(false);
    expect(seen.opened).toBe(0);
  });

  it('forgets a partner’s copies under her own prefix, never the owner’s', async () => {
    const seen = fakeIndexedDB();
    await viewer.forgetDataCopies('partner');
    expect(seen.deleted.sort()).toEqual(['partner:superapp-copies', 'partner:superapp-data']);
  });

  it('leaves nothing behind when the database was never made', async () => {
    const seen = fakeIndexedDB({ exists: false });
    await viewer.forgetDataCopies('owner');
    expect(seen.aborted).toBe(true);
    expect(seen.deleted).toEqual([]);
  });

  it('can never hold up the start, even if the browser never answers', async () => {
    vi.useFakeTimers();
    fakeIndexedDB({ blocked: true });
    const pending = viewer.forgetDataCopies('owner', 1500);
    await vi.advanceTimersByTimeAsync(1600);
    await expect(pending).resolves.toBeUndefined();
  });

  it('does nothing in a browser without IndexedDB', async () => {
    delete globalThis.indexedDB;
    await expect(viewer.forgetDataCopies('owner')).resolves.toBeUndefined();
  });

  it('a late answer that differs reloads the page, and one that agrees only confirms', async () => {
    fakeIndexedDB();
    await viewer.resolveViewer({ fetchMe: async () => null });
    const reload = vi.fn();
    const order = [];
    reload.mockImplementation(() => order.push('reload'));
    await viewer.confirmViewer({ fetchMe: async () => PARTNER_ME, reload, beforeReload: () => order.push('stop saving') });
    expect(reload).toHaveBeenCalledTimes(1);
    // The copies store stops before the departing person's copies are deleted, so a
    // save on the way out cannot write them back (review, 2026-11-15).
    expect(order).toEqual(['stop saving', 'reload']);

    await load('owner');
    await viewer.resolveViewer({ fetchMe: async () => null });
    const again = vi.fn();
    await viewer.confirmViewer({ fetchMe: async () => OWNER_ME, reload: again });
    expect(again).not.toHaveBeenCalled();
    expect(viewer.getViewer().known).toBe(true);
  });
});

describe('browser storage, one person at a time', () => {
  it('is the real localStorage for the owner, so his keys are untouched', async () => {
    await viewer.resolveViewer({ fetchMe: async () => OWNER_ME });
    expect(viewer.viewerStorage()).toBe(globalThis.localStorage);
    viewer.viewerStorage().setItem('superapp.arrange.v1', '{"a":1}');
    expect(localStorage.getItem('superapp.arrange.v1')).toBe('{"a":1}');
  });

  it('keeps hers under her prefix, and the two never see each other’s', async () => {
    localStorage.setItem('superapp.arrange.v1', '{"his":true}');
    localStorage.setItem('super-app:board:money:spending', '{"order":["his"]}');
    await viewer.resolveViewer({ fetchMe: async () => PARTNER_ME });
    const hers = viewer.viewerStorage();
    expect(hers.getItem('superapp.arrange.v1')).toBeNull();
    expect(hers.getItem('super-app:board:money:spending')).toBeNull();
    hers.setItem('superapp.arrange.v1', '{"hers":true}');
    expect(localStorage.getItem('partner:superapp.arrange.v1')).toBe('{"hers":true}');
    // His is exactly as he left it.
    expect(localStorage.getItem('superapp.arrange.v1')).toBe('{"his":true}');
    expect(hers.getItem('superapp.arrange.v1')).toBe('{"hers":true}');
  });

  it('lists and clears only the keys of the person looking', async () => {
    localStorage.setItem('his', '1');
    await viewer.resolveViewer({ fetchMe: async () => PARTNER_ME });
    const hers = viewer.viewerStorage();
    hers.setItem('a', '1');
    hers.setItem('b', '2');
    expect(hers.length).toBe(2);
    expect([hers.key(0), hers.key(1)].sort()).toEqual(['a', 'b']);
    hers.removeItem('a');
    expect(hers.length).toBe(1);
    hers.clear();
    expect(hers.length).toBe(0);
    expect(localStorage.getItem('his')).toBe('1');
  });

  it('is null where the browser gives no storage, as before', async () => {
    const real = Object.getOwnPropertyDescriptor(globalThis, 'localStorage');
    Object.defineProperty(globalThis, 'localStorage', { configurable: true, get() { throw new Error('blocked'); } });
    try {
      expect(viewer.viewerStorage()).toBeNull();
      const result = await viewer.resolveViewer({ fetchMe: async () => PARTNER_ME });
      expect(result.person).toBe('partner');
    } finally {
      Object.defineProperty(globalThis, 'localStorage', real);
    }
  });
});

describe('what the app keeps under a person’s name', () => {
  // The real modules, with her as the viewer: each must read and write her keys.
  it('the board, the accents, the folds and the arrangements go under her prefix, never his', async () => {
    localStorage.setItem('super-app:board:t', JSON.stringify({ order: ['his'] }));
    localStorage.setItem('super-app:accents', JSON.stringify({ trip: 'blue' }));
    await viewer.resolveViewer({ fetchMe: async () => PARTNER_ME });

    const { readLayout } = await import('./Board.jsx');
    expect(readLayout('t').order).toEqual([]);                       // not his
    viewer.viewerStorage().setItem('super-app:board:t', JSON.stringify({ order: ['x'] }));
    expect(readLayout('t').order).toEqual(['x']);
    expect(localStorage.getItem('super-app:board:t')).toContain('his');          // his, untouched

    const { readAccents, writeAccents } = await import('./accents.js');
    expect(readAccents()).toEqual({});                                // not his blue Trip
    writeAccents({ money: 'green' });
    expect(localStorage.getItem('partner:super-app:accents')).toContain('green');
    expect(JSON.parse(localStorage.getItem('super-app:accents'))).toEqual({ trip: 'blue' });

    const folds = await import('./folds.js');
    folds.setFolded('money:spending-shops', true);
    expect([...Array(localStorage.length).keys()].map((i) => localStorage.key(i))
      .filter((k) => k.includes('folded')).every((k) => k.startsWith('partner:'))).toBe(true);

    const arrange = await import('./arrange.js');
    arrange.resetArrangements();
    expect(localStorage.getItem('superapp.arrange.v1')).toBeNull();
  });

  it('the data stores name their IndexedDB keys for the person, so hers is a different copy from his', async () => {
    const seen = [];
    vi.doMock('idb-keyval', () => ({
      get: vi.fn(async (k) => { seen.push(['get', k]); }), set: vi.fn(async (k) => { seen.push(['set', k]); }), del: vi.fn(),
    }));
    globalThis.indexedDB = globalThis.indexedDB || {};
    vi.resetModules();
    viewer = await import('./viewer.js');
    await viewer.resolveViewer({ fetchMe: async () => PARTNER_ME });
    const { persister } = await import('./store/client.js');
    await persister.restoreClient();
    const copies = await import('./store/copies.js');
    await copies.restoreCopies();
    expect(seen.map(([, k]) => k).sort()).toEqual(['partner:superapp-copies', 'partner:superapp-data']);
    vi.doUnmock('idb-keyval');
  });
});

describe('what this module may depend on', () => {
  // Every module that keeps something in the browser imports this one. If it imported (or dynamically
  // imported) anything that imports it back, even through a shared chunk, the app could never start
  // after a sign-in change: it did, once, with idb-keyval, while it still held a top-level await.
  it('is React and nothing else: no other import, static or dynamic', () => {
    const source = readFileSync(resolve(process.cwd(), 'src/shared/viewer.js'), 'utf8')
      .replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '');
    expect([...source.matchAll(/^import .* from '([^']+)'/gm)].map((m) => m[1])).toEqual(['react']);
    expect(source).not.toMatch(/\bimport\(/);
  });
});

describe('no part of the app reads the browser’s storage around the person', () => {
  const files = (dir) => readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return files(path);
    return /\.(jsx?|mjs)$/.test(name) && !/\.test\./.test(name) ? [path] : [];
  });
  const code = (text) => text.replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '').replace(/\s\/\/ .*$/gm, '');

  it('reads and writes localStorage only through viewerStorage(), and IndexedDB keys only through viewerKey()', () => {
    const src = resolve(process.cwd(), 'src');
    const bypass = [];
    for (const file of files(src)) {
      const rel = relative(src, file);
      if (rel === 'shared/viewer.js' || rel === 'shared/States.jsx') continue;   // the one place; and the states page's own memory
      const text = code(readFileSync(file, 'utf8'));
      if (/\blocalStorage\b/.test(text)) bypass.push(`${rel}: localStorage`);
      if (/idb-keyval/.test(text) && !/viewerKey\(/.test(text)) bypass.push(`${rel}: IndexedDB key without viewerKey`);
    }
    expect(bypass, 'go through viewerStorage() / viewerKey() (shared/viewer.js) so a key is the looking person’s').toEqual([]);
  });
});
