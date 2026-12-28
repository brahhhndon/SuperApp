// One API client for all three sections.
//
// dining's `request()` is the base — it already handled query params, 204s and
// error extraction, where kitchen's wrapper handled only the last two. What is
// new is the section prefix: every call names which backend it is for, so the
// three-services-today / one-service-after-Phase-4 split lives in exactly one
// place (this file plus the dev proxy) instead of being spread through every
// component.
//
// Phase 2.4 adds three things every call now does (docs/ARCHITECTURE.md §3):
//
//   * sends `X-Requested-With: XMLHttpRequest` and `credentials: 'same-origin'`,
//     so when the Cloudflare Access session ends the answer is a 401 rather
//     than a login page; a 401 raises the shell's "Sign in again" banner;
//   * keeps every GET's answer in the device's copy (`store/copies.js`);
//   * answers a GET from that copy when the network is not there at all, and
//     says so through the shell's banner ("Updated 2 h ago"). Cloudflare's own
//     error page (the server restarting) and a request that hangs count as no
//     network; an error the server itself returned is the server's answer.
//
// Note what is deliberately absent: any call to a reservation platform.
// Availability only ever enters dining through a human-run scan (SPEC §6), and
// that boundary is worth keeping visible in the client too.

import { recallCopy, rememberCopy, whenRestored } from './store/copies.js';
import { localDay, now } from './store/clock.js';
import { BACK_EVENT, copiesShown, noteNotShown, noteOnline, noteServedFromCopy, noteSignedOut } from './store/status.js';

/** Sent on every call: Cloudflare Access answers 401 to it instead of a login page. */
export const XHR_HEADER = { 'X-Requested-With': 'XMLHttpRequest' };

/**
 * A request the page started before any of this code ran: index.html starts
 * Date Night's first screen with the section's code (build/section-preload.js).
 * The first GET of that URL takes it instead of asking again. Taken once, and
 * only fresh: one left untaken while you were elsewhere is never reused.
 */
const EARLY_MAX_AGE_MS = 15000;

export function takeEarly(url) {
  const early = globalThis.__superappEarly;
  const entry = early && early[url];
  if (!entry) return null;
  delete early[url];
  return performance.now() - entry.at < EARLY_MAX_AGE_MS ? entry.response : null;
}

/**
 * `fetch` for this app's own API, used by every client here and in the
 * sections (city, dining and kitchen keep their own error handling and call
 * this instead of `fetch`). Adds the header and credentials, raises the
 * signed-out banner on a 401, keeps each GET's JSON answer, and answers a GET
 * from that copy when there is no network at all. `keep: false` skips the
 * copy, for `/api/sync`, whose answers become the mirror rather than a page.
 */
export async function apiFetch(url, init = {}, { keep = true } = {}) {
  const method = (init.method || 'GET').toUpperCase();
  let response;
  try {
    const asked = (method === 'GET' && takeEarly(url)) || fetch(url, {
      ...init,
      headers: { ...XHR_HEADER, ...(init.headers || {}) },
      credentials: 'same-origin',
    });
    response = await (keep && method === 'GET' ? orHung(asked, url) : asked);
    if (keep && method === 'GET' && fromTheGateway(response) && recallCopy(url)) throw new Error('No answer from the server');
  } catch (err) {
    if (err?.name === 'AbortError') throw err;
    // The copy may still be loading on a launch with no network.
    if (keep && method === 'GET') await whenRestored();
    const saved = keep && method === 'GET' ? recallCopy(url) : null;
    if (saved) {
      noteServedFromCopy(saved.at, url);
      return new Response(JSON.stringify(replayed(saved.data)), {
        status: 200, headers: { 'Content-Type': 'application/json', 'X-Served-From': 'device' },
      });
    }
    // The browser's own words for "no network" are "Failed to fetch"
    // (Chrome), "Load failed" (Safari) and "NetworkError when attempting to
    // fetch resource" (Firefox), and screens showed them as they came.
    throw new ApiError(method === 'GET'
      ? 'No connection, and this device has no saved copy of this yet.'
      : 'No connection. Try again when you’re back online.', 0, null);
  }
  if (response.status === 401) noteSignedOut();
  if (response.ok) {
    noteOnline(method === 'GET' ? url : '');
    if (keep && method === 'GET' && typeof response.json === 'function') {
      // The copy comes from the parse the caller does anyway. A clone parsed
      // a second time — the trip's places are most of a megabyte — cost the
      // trip screen 0.6 s of first paint in Lighthouse (2026-10-22).
      const parse = response.json.bind(response);
      response.json = async () => {
        const data = await parse();
        rememberCopy(url, data);
        return data;
      };
      // Date Night reads the body as text and parses it itself; a copy is
      // kept from that read too, when the body is JSON.
      if (typeof response.text === 'function') {
        const read = response.text.bind(response);
        response.text = async () => {
          const text = await read();
          try { rememberCopy(url, JSON.parse(text)); } catch { /* not JSON: nothing to keep */ }
          return text;
        };
      }
    }
  }
  return response;
}

/**
 * How long a read may hang before this device's copy is shown instead: a phone in
 * the subway keeps its connection and hears nothing, and the browser waits a minute.
 * Only when there is a copy to show; without one, the wait goes on.
 */
const HUNG_MS = 15000;

function orHung(asked, url) {
  let timer;
  const hung = new Promise((_, reject) => {
    timer = setTimeout(() => { if (recallCopy(url)) reject(new Error('No answer in time')); }, HUNG_MS);
  });
  return Promise.race([asked, hung]).finally(() => clearTimeout(timer));
}

/** Long enough for the screens to have read themselves again. */
export const CHECK_AFTER_MS = 3000;

/**
 * Back online, and the screens have read themselves again: what is left was read once and is asked for
 * by nobody (what a place costs, a write-up opened by hand). Each is asked for here, and one the server
 * still answers the same is current as drawn. One it answers differently is old on screen, so it goes on
 * counting, and its copy is left as it was: it is what was drawn, and what the next look compares with.
 */
async function checkTheRest() {
  await Promise.all(copiesShown().map(async (url) => {
    const drawn = recallCopy(url);
    if (!drawn) return;
    try {
      const response = await fetch(url, { headers: XHR_HEADER, credentials: 'same-origin' });
      if (response.ok && JSON.stringify(await response.json()) === JSON.stringify(drawn.data)) noteNotShown(url);
    } catch { /* gone again: it still counts */ }
  }));
}

globalThis.addEventListener?.(BACK_EVENT, () => { setTimeout(checkTheRest, CHECK_AFTER_MS); });

/** Cloudflare's or a proxy's own "server not reachable" page, never the app's JSON. */
function fromTheGateway(response) {
  if (![502, 503, 504].includes(response.status) && !(response.status >= 520 && response.status <= 530)) return false;
  return !String(response.headers?.get?.('Content-Type') || '').includes('json');
}

/**
 * A saved answer as it is replayed. Its `server_now` is the server's clock when the
 * copy was saved, not now: a screen that learned the time from it set the app's one
 * clock back by as long as the network had been gone, so the Launch pad's countdown
 * looped and fired late, and a week-old copy wound it back a week (review, 2026-11-15).
 * Without it, nothing learns the clock from a replay (store/clock.js).
 */
function replayed(data) {
  if (!data || typeof data !== 'object' || Array.isArray(data) || !('server_now' in data)) return data;
  const { server_now: _stale, ...rest } = data;
  return rest;
}

export class ApiError extends Error {
  constructor(message, status, body) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.body = body;
  }
}

/**
 * The words to show for a failed answer: the server's own when it sent any
 * (`error`, FastAPI's `detail`, or the kitchen's `detail.error`), else the
 * status. Kitchen read only `error`, so "Add ingredients and instructions
 * before saving" reached the screen as "400 Bad Request" (Oct 29).
 */
export function failureMessage(response, payload) {
  const message = (payload && (payload.error || payload.detail?.error || payload.detail))
    || `${response.status} ${response.statusText}`;
  return typeof message === 'string' ? message : 'Request failed';
}

function buildUrl(section, path, params) {
  let url = `/api/${section}${path}`;
  if (!params) return url;
  const query = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== '') query.append(key, value);
  });
  const qs = query.toString();
  return qs ? `${url}?${qs}` : url;
}

/**
 * The trip on screen (2026-11-11). The trip section holds more than one trip, and every
 * route in it is for one: `?trip=<id>`. The trip screen says which it is showing once
 * (`setActiveTrip`) and every request to the trip section carries it, so no call among the
 * hundred in the trip screens repeats it and none can forget it. `isDefault` marks the trip
 * the section was built around (Mexico City), whose offline copies keep their old keys.
 */
let activeTrip = null;

export function setActiveTrip(id, isDefault = false) {
  activeTrip = id ? { id, isDefault: Boolean(isDefault) } : null;
}

export function getActiveTrip() {
  return activeTrip;
}

/**
 * Whether a request names the trip on screen. Not one about the trips themselves (`/trips`, `/trips/{id}/pin`,
 * `/trips/{id}/trash`, the place search): each is for the whole list or names its trip in its own address, and
 * the server answers 404 to a `?trip=` it has hidden. The list reload after trashing the trip on screen carried
 * the trashed id, got that 404, and left the screen on a trip that was gone (review H1, 2026-11-11).
 */
const aboutTheTrip = (section, path) => section === 'trip' && !/^\/trips(\/|$)/.test(path);

async function request(section, path, { method = 'GET', body, params: given, signal, keep = true, headers } = {}) {
  const params = aboutTheTrip(section, path) && activeTrip && !(given && 'trip' in given) ? { ...given, trip: activeTrip.id } : given;
  /* FormData goes through untouched. Stringifying it produces the literal
     "[object FormData]", and setting a Content-Type header stops the browser
     writing its own multipart boundary — so the request arrives well-formed
     according to its headers and empty according to its body, which the server
     reports as a missing field rather than as a broken request. */
  const multipart = typeof FormData !== 'undefined' && body instanceof FormData;
  const response = await apiFetch(buildUrl(section, path, params), {
    method,
    // `headers`: a request's own, such as Money's Face ID unlock.
    headers: { ...(body === undefined || multipart ? {} : { 'Content-Type': 'application/json' }), ...(headers || {}) },
    body: body === undefined ? undefined : (multipart ? body : JSON.stringify(body)),
    signal,
  }, { keep });

  if (response.status === 204) return null;

  // A 403 from the access gate returns JSON; a proxy or tunnel failure may not.
  // Falling back to null rather than throwing on the parse keeps the status
  // code — which is the useful part — instead of losing it to a SyntaxError.
  const payload = await response.json().catch(() => null);

  if (!response.ok) {
    throw new ApiError(failureMessage(response, payload), response.status, payload);
  }
  return payload;
}

/** A client bound to one section, so callers never repeat the prefix. */
export function clientFor(section) {
  return {
    get: (path, options) => request(section, path, { ...options, method: 'GET' }),
    post: (path, body, options) => request(section, path, { ...options, method: 'POST', body }),
    /* A file. Named rather than left to `post` so a caller cannot reach for
       multipart by accident, and so the one section that needs it does not
       hand-write a URL — which is the thing prefix.test.js forbids. */
    upload: (path, form, options) => request(section, path, { ...options, method: 'POST', body: form }),
    put: (path, body, options) => request(section, path, { ...options, method: 'PUT', body }),
    patch: (path, body, options) => request(section, path, { ...options, method: 'PATCH', body }),
    del: (path, options) => request(section, path, { ...options, method: 'DELETE' }),
    // The address itself, for a form that submits to it (calendarFile.js).
    url: (path) => buildUrl(section, path),
  };
}

export const dining = clientFor('dining');
export const kitchen = clientFor('kitchen');
export const city = clientFor('city');
export const career = clientFor('career');
export const trip = clientFor('trip');
export const money = clientFor('money');
/* Quick capture: served by the merged app at /api/capture (server/capture.py),
   which belongs to no section; `capture` sits in the section slot. */
export const capture = clientFor('capture');
/* Today's own writes (server/today_store.py): a card's Done, Dismiss and "Less
   like this", the feedback log, the mode chip's tap and the evening shutdown,
   each kept for the person asking. Served by the merged app at /api/today. */
export const today = clientFor('today');

/**
 * One date across all three sections.
 *
 * The only call in the app with no section prefix, because it belongs to no
 * section: `/api/day/{date}` is served by the merged app itself, which is the
 * only place that can reach all three databases. It lives here rather than in a
 * section client for exactly that reason — and because the prefix guard is
 * right to refuse a bare `/api/` literal anywhere else.
 */
export function fetchDay(date, { brief = false } = {}) {
  // `day` in the section slot. `buildUrl` composes `/api/<section><path>`, and
  // the merged app serves `/api/day/<date>` — so the shape already fits without
  // a second URL builder, and every request still goes through one place.
  // `brief` adds the day in one sentence to the same answer, so the two are
  // drawn together and the sentence never arrives late and moves the day.
  return request('day', `/${encodeURIComponent(date)}`, brief ? { params: { brief: true } } : {});
}

/** That day is not on screen any more, so a saved copy of it says nothing about the screen (status.js). */
export function dayLeft(date) {
  [undefined, { brief: true }].forEach((params) => noteNotShown(buildUrl('day', `/${encodeURIComponent(date)}`, params)));
}

/**
 * One week's summary strip (`/api/week-strip`): 7 days of section density pips
 * around `around` (YYYY-MM-DD), or the current week when omitted.
 */
export function fetchWeekStrip(around) {
  return request('week-strip', '', around ? { params: { around } } : {});
}

/** As `dayLeft`, for a week's strip. */
export function weekStripLeft(around) {
  noteNotShown(buildUrl('week-strip', '', { around }));
}

/**
 * The phone's Home (`/api/home`): one live line per section and the one
 * thing up next. Prefix-less like `fetchDay`, for the same reason — the merged
 * app serves it, since only it can reach every section.
 */
export function fetchHome() {
  // The phone's date, which settles whose clock is meant when a trip and home are on two (server/main.py
  // `_today_now`). A header, so the saved copy keeps one address.
  return request('home', '', { headers: { 'X-Local-Day': localDay(now()) } });
}

/**
 * The Sunday review and the weekly goals (`/api/review`, server/review.py).
 * Prefix-less like `fetchDay`: only the merged app can reach every section.
 */
export const review = {
  get: (today) => request('review', '', { params: { today } }),
  finish: (skipped) => request('review', '/done', { method: 'POST', body: { skipped } }),
  setGoal: (id, target) => request('review', '/goals', { method: 'PUT', body: { [id]: target } }),
};

/**
 * Scheduled jobs, across all four sections.
 *
 * Prefix-less like `fetchDay`, and for the same reason: `/api/schedules` is
 * served by the merged app itself, because there are four `Scheduler`
 * instances in the process and no section can see the others. `schedules` goes
 * in the section slot so every request still goes through one URL builder.
 */
export const schedules = {
  list: () => request('schedules', ''),
  change: (jobId, body) =>
    request('schedules', `/${encodeURIComponent(jobId)}`, { method: 'PUT', body }),
  reset: (jobId) =>
    request('schedules', `/${encodeURIComponent(jobId)}`, { method: 'DELETE' }),
  runNow: (jobId) =>
    request('schedules', `/${encodeURIComponent(jobId)}/run`, { method: 'POST' }),
  /** Which sections answer: `{ status: 'ok' | 'degraded', failed, sections }`. */
  sectionStatus: () => request('status', ''),
};

/**
 * Look for something across all four sections at once.
 *
 * Prefix-less like `fetchDay`, and for the same reason: `/api/search` is served
 * by the merged app itself, because no section can see the others.
 *
 * The words go in a POST body, never the address: an address lands in the
 * server's access log and in this device's kept copies of GET answers, and a
 * search for an employer or a salary would sit in both (sweep, 2026-11-05).
 */
export function searchEverything(q, { signal } = {}) {
  return request('search', '', { method: 'POST', body: { q }, signal });
}

export const __testing = { buildUrl, request };
