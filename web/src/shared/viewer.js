import { useSyncExternalStore } from 'react';

/**
 * Who is looking (the owner's partner signs in too, 2026-11-11).
 *
 * The server decides (`GET /api/me`, core/access.py): `owner` or `partner`, and
 * the sections that person may open. This module holds the answer for the rest
 * of the web app, which asks it three things and never asks the server again:
 *
 *   * `sections`: the shell draws, routes and searches only those (sections.js),
 *     so Career is not in her dock, her palette, her search or her routes;
 *   * `viewerKey` / `viewerStorage`: every key the app keeps in the browser is
 *     namespaced by person, so a shared device, or a browser she signs into, never
 *     mixes hers with his. The owner's keys are NOT renamed (no prefix), so
 *     everything he has arranged, folded or hidden keeps working untouched;
 *   * `getViewer().ownerName`: what to call him on her screen, and `partnerName`
 *     what to call her on his (Date Night's votes, 2026-11-14).
 *
 * **Nothing waits for the server.** Many modules read storage as they are imported,
 * so the viewer is known the moment this module is: the person this device last had
 * (PERSON_KEY, never namespaced, with the sections that person had), or the owner
 * when it has had none (which is also what a test sees). main.jsx then asks the
 * server (`index.html` has already started the request) and **draws nothing until
 * the answer is in**, so a guess is never shown. A different person from the one
 * assumed is a sign-in change on a shared device: the departing person's saved
 * copies of the server's answers (IndexedDB) are deleted, and the page reloads, so
 * every module starts again under the new namespace.
 *
 * A top-level await here would be tidier and is not used: it made the bundler pull
 * every module that imports this one out of the entry file (ten more files in front
 * of the first paint, and a runtime file of its own).
 */

export const PERSON_KEY = 'super-app:person';
const ME_KEY = 'super-app:me';

/** Every section id the server can name ("today" is Home). */
export const ALL_SECTIONS = ['today', 'dining', 'kitchen', 'city', 'trip', 'money', 'career'];

// IndexedDB (store/copies.js). `superapp-data` was the removed mirror's (Dec 2026): a device may still hold one.
const DATA_KEYS = ['superapp-data', 'superapp-copies'];
const OWNER_NAME = 'Owner';
const PARTNER_NAME = 'Partner';
const named = (value, fallback) => (typeof value === 'string' && value.trim() ? value.trim() : fallback);

const rawLocal = () => {
  try { return globalThis.localStorage || null; } catch { return null; }
};

const knownSections = (list) => list.filter((id) => ALL_SECTIONS.includes(id));

/** The person this device last had, and what the server last said they may open. */
function remembered() {
  const raw = rawLocal();
  try {
    const person = raw?.getItem(PERSON_KEY);
    if (person !== 'owner' && person !== 'partner') return null;
    const me = JSON.parse(raw.getItem(ME_KEY) || 'null');
    const sections = me && Array.isArray(me.sections) ? knownSections(me.sections) : null;
    return {
      person,
      // A partner whose last answer is missing is never shown Career; an owner is shown everything.
      sections: sections || (person === 'owner' ? ALL_SECTIONS : ALL_SECTIONS.filter((id) => id !== 'career')),
      ownerName: named(me?.owner_name, OWNER_NAME),
      partnerName: named(me?.partner_name, PARTNER_NAME),
    };
  } catch { return null; }
}

let state = {
  person: 'owner', known: false, sections: ALL_SECTIONS, ownerName: OWNER_NAME, partnerName: PARTNER_NAME, email: null,
  ...remembered(),
};
const listeners = new Set();

/** The key prefix for a person: none for the owner, so his existing keys are his. */
export const prefixOf = (person) => (person === 'owner' || !person ? '' : `${person}:`);

export function getViewer() {
  return state;
}

export function setViewer(next) {
  state = { ...state, ...next };
  listeners.forEach((fn) => fn());
}

/** For a component: re-draws when the answer arrives or changes. */
export function useViewer() {
  return useSyncExternalStore(
    (fn) => { listeners.add(fn); return () => listeners.delete(fn); },
    getViewer,
    getViewer,
  );
}

export const isPartner = () => state.person === 'partner';
export const canSee = (section) => state.sections.includes(section);

/** A browser-storage key (or IndexedDB key) for the person looking. */
export const viewerKey = (key) => `${prefixOf(state.person)}${key}`;

const scopes = new Map();
function scoped(raw, prefix) {
  const mine = () => {
    const out = [];
    for (let i = 0; i < raw.length; i += 1) {
      const k = raw.key(i);
      if (k && k.startsWith(prefix)) out.push(k);
    }
    return out;
  };
  return {
    getItem: (k) => raw.getItem(prefix + k),
    setItem: (k, v) => raw.setItem(prefix + k, v),
    removeItem: (k) => raw.removeItem(prefix + k),
    key: (i) => mine().map((k) => k.slice(prefix.length))[i] ?? null,
    get length() { return mine().length; },
    clear: () => mine().forEach((k) => raw.removeItem(k)),
  };
}

/**
 * `localStorage` for the person looking. The owner's is the real one, untouched;
 * anyone else's is the same store under their own prefix. Null where the browser
 * gives none (a private window), as `globalThis.localStorage` did.
 */
export function viewerStorage() {
  const raw = rawLocal();
  const prefix = prefixOf(state.person);
  if (!raw || !prefix) return raw;
  if (!scopes.has(prefix) || scopes.get(prefix).raw !== raw) scopes.set(prefix, { raw, store: scoped(raw, prefix) });
  return scopes.get(prefix).store;
}

/**
 * Delete one person's copies of the server's answers: they must never outlive a sign-in
 * change. Written against IndexedDB itself, not idb-keyval (which keeps them, in its
 * `keyval-store` database), so this module imports nothing of the app's. It cannot hang
 * the start either: a wait of its own ends it.
 */
export function forgetDataCopies(person, waitMs = 1500) {
  if (typeof indexedDB === 'undefined') return Promise.resolve();
  const keys = DATA_KEYS.map((key) => `${prefixOf(person)}${key}`);
  const done = new Promise((resolve) => {
    try {
      const open = indexedDB.open('keyval-store');
      open.onerror = () => resolve();
      open.onblocked = () => resolve();
      // The database was never made: nothing to forget, and nothing to leave behind.
      open.onupgradeneeded = () => { try { open.transaction.abort(); } catch { /* resolved by onerror */ } };
      open.onsuccess = () => {
        const db = open.result;
        const close = () => { try { db.close(); } catch { /* closed */ } resolve(); };
        try {
          if (!db.objectStoreNames.contains('keyval')) { close(); return; }
          const tx = db.transaction('keyval', 'readwrite');
          keys.forEach((key) => tx.objectStore('keyval').delete(key));
          tx.oncomplete = close;
          tx.onerror = close;
          tx.onabort = close;
        } catch { close(); }
      };
    } catch { resolve(); }
  });
  return Promise.race([done, new Promise((resolve) => { setTimeout(resolve, waitMs); })]);
}

const STILL_ASKING = Symbol('still asking');
const online = () => globalThis.navigator?.onLine !== false;

/**
 * The server's answer, or null. After `timeoutMs` it stops waiting only when this
 * device is offline; a request still on its way is waited for up to `patienceMs`.
 * Giving up at 2.5 s on a slow answer drew the shell as the last person this browser
 * had, his Career and recent searches on her screen, until the answer reloaded it
 * (review, 2026-11-15). A request that fails is null at once, as before.
 */
async function askServer(fetchMe, timeoutMs, patienceMs = timeoutMs) {
  const asked = (async () => {
    try { return await fetchMe(); } catch { return null; }
  })();
  const after = (ms) => new Promise((resolve) => { setTimeout(() => resolve(STILL_ASKING), ms); });
  const first = await Promise.race([asked, after(timeoutMs)]);
  if (first !== STILL_ASKING) return first;
  if (!online() || patienceMs <= timeoutMs) return null;
  const second = await Promise.race([asked, after(patienceMs - timeoutMs)]);
  return second === STILL_ASKING ? null : second;
}

const defaultFetchMe = async () => {
  // index.html asks as the page loads (window.__me), so the answer is usually in by the
  // time the scripts are; otherwise ask now. Taken once: a request that failed at launch
  // answered every later ask with the same nothing.
  const early = globalThis.__me;
  if (early) {
    globalThis.__me = null;
    const answer = await early;
    if (answer) return answer;
  }
  const response = await fetch('/api/me', { credentials: 'same-origin', cache: 'no-store', headers: { Accept: 'application/json' } });
  return response.ok ? response.json() : null;
};

const personOf = (me) => (me && (me.person === 'owner' || me.person === 'partner') ? me.person : null);

function take(me) {
  const sections = Array.isArray(me.sections) ? knownSections(me.sections) : ALL_SECTIONS;
  const ownerName = named(me.owner_name, OWNER_NAME);
  const partnerName = named(me.partner_name, PARTNER_NAME);
  const raw = rawLocal();
  try {
    raw?.setItem(PERSON_KEY, me.person);
    raw?.setItem(ME_KEY, JSON.stringify({ sections, owner_name: ownerName, partner_name: partnerName }));
  } catch { /* remembered next time */ }
  return { person: me.person, known: true, sections, ownerName, partnerName, email: me.email || null };
}

/**
 * Ask who is looking, once, before anything is drawn. Returns the viewer, plus
 * `switched` when the answer is a different person from the one this page assumed
 * (the caller reloads, so every module starts under the right namespace). The server's
 * answer wins; with none (offline, a slow network) the assumption stands and `known`
 * stays false, for `confirmViewer` to settle later.
 */
export async function resolveViewer({ fetchMe = defaultFetchMe, timeoutMs = 2500, patienceMs = 10000 } = {}) {
  const me = await askServer(fetchMe, timeoutMs, patienceMs);
  const person = personOf(me);
  if (!person) return { ...state, switched: false };
  const assumed = state.person;
  const assumedSections = state.sections;
  const switched = person !== assumed;
  // The namespace this page assumed is not theirs: its saved copies of the server's answers go.
  if (switched) await forgetDataCopies(assumed);
  setViewer(take(me));
  // The same person, but what they may open changed: sections.js read the list as it
  // loaded, so the old one stood until the next visit. Reloaded once it is saved here,
  // so a browser that cannot keep it does not reload for ever (review, 2026-11-15).
  const sameList = (a, b) => a.length === b.length && a.every((id) => b.includes(id));
  const sectionsMoved = !switched && !sameList(assumedSections, state.sections)
    && sameList(remembered()?.sections || [], state.sections);
  return { ...state, switched: switched || sectionsMoved };
}

/** The answer arriving after the page is up (a slow start): reload if it changes who is looking. */
export async function confirmViewer({
  fetchMe = defaultFetchMe, reload = () => globalThis.location?.reload(), beforeReload = () => {},
} = {}) {
  if (state.known) return;
  const me = await askServer(fetchMe, 8000);
  const person = personOf(me);
  if (!person) return;
  if (person !== state.person) {
    // Nothing of the assumed person's is written again on the way out (main.jsx
    // stops the copies store): a save during unload put back what was just deleted.
    beforeReload();
    await forgetDataCopies(state.person);
    take(me);
    reload();
  } else {
    setViewer(take(me));
  }
}

/**
 * Until the server says who this is, ask again: now, when the connection or the app comes
 * back, and a few times after. It asked once, eight seconds after an offline start, so a
 * phone opened underground kept the last person's guess all day (review, Dec 24 2026).
 */
export function keepAskingWho(options = {}, { waits = [15000, 60000, 300000] } = {}) {
  let asking = false;
  const ask = async () => {
    if (asking || state.known || document.visibilityState === 'hidden') return;
    asking = true;
    try { await confirmViewer(options); } catch { /* asked again below */ } finally { asking = false; }
    if (state.known) stop();
  };
  const timers = waits.map((ms) => setTimeout(ask, ms));
  function stop() {
    timers.forEach(clearTimeout);
    window.removeEventListener('online', ask);
    document.removeEventListener('visibilitychange', ask);
  }
  window.addEventListener('online', ask);
  document.addEventListener('visibilitychange', ask);
  ask();
  return stop;
}
