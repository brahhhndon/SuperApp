/**
 * city's API client.
 *
 * Every path is prefixed with `/api/city` in one place — the standalone page
 * called `/api/events` directly, and the shell routes three backends behind one
 * hostname. `web/vite.config.js` proxies the prefix in development; in Phase 4
 * it stops being a proxy and becomes a router.
 */

import { apiFetch } from '../../shared/api.js';

const BASE = '/api/city';

async function request(path, options = {}) {
  const response = await apiFetch(BASE + path, options);
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    throw new Error(body?.error || `The server returned ${response.status}`);
  }
  return body;
}

/**
 * The URL for a path that is *not* fetched — a form action, an <a href>, an
 * <img src>. Same prefixing `request` does, in the same one place.
 *
 * dining learned this the hard way: its .ics download was written as a literal
 * `href="/api/planned-nights/export.ics"`, which was correct on its own
 * hostname and a 404 behind `/api/dining`. Anything that builds a URL comes
 * through here.
 */
export function url(path) {
  return BASE + path;
}

/** Events kept for later. Soonest first, past ones behind. */
export function fetchSaved() {
  return request('/saved');
}

export function saveEvent(event) {
  return request('/saved', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(event),
  });
}

export function unsaveEvent(eventKey) {
  return request(`/saved/${encodeURIComponent(eventKey)}`, { method: 'DELETE' });
}

/** The borough registry: which are enabled, their neighborhoods and zips. */
export function fetchBoroughs() {
  return request('/boroughs');
}

/**
 * Run a search.
 *
 * The server answers `{success, data}` or `{success: false, error}` rather than
 * a status code, so a failed search arrives as a 200 and has to be unwrapped
 * here instead of thrown by `request`.
 */
export async function searchEvents(params) {
  const body = await request('/events', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(params),
  });
  if (!body?.success) {
    throw new Error(body?.error || 'Something went wrong. Please try again.');
  }
  return body.data;
}

export function saveDigest(payload) {
  return request('/digest', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

export function listDigests() {
  return request('/digests');
}

export function fetchDigest(filename) {
  return request(`/digests/${encodeURIComponent(filename)}`);
}

export function fetchSourceHealth() {
  return request('/health/sources');
}

/**
 * Follows: an artist or a venue, and the shows they announce
 * (apps/city/follows.py). Kept per person on the server: hers are hers.
 * `{ follows, shows, lidarr? }`; `lidarr` is the owner's alone.
 */
export function fetchFollows() {
  return request('/follows');
}

/** Follow one. `event` is the listing it was followed from (known, not news). */
export function follow(kind, name, event) {
  return request('/follows', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ kind, name, ...(event ? { event } : {}) }),
  });
}

/** Stop following one. Answers `{ removed, undo }`; `undo` is the token `restoreFollow` takes. */
export function unfollow(id) {
  return request(`/follows/${encodeURIComponent(id)}`, { method: 'DELETE' });
}

/** Undo an unfollow: the follow comes back as it was, its found shows and seen dates with it. */
export function restoreFollow(undo) {
  return request('/follows/restore', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ undo }),
  });
}

/** Follow every artist in the owner's Lidarr library. Answers `{ added: [ids], said }`. */
export function importFromLidarr() {
  return request('/follows/lidarr', { method: 'POST' });
}

export function undoLidarrImport(ids) {
  return request('/follows/lidarr/undo', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ids }),
  });
}

/**
 * Pins for the map (apps/city/venue_geo.py): `venues` is [{ venue, address }],
 * the answer `{ pins: [{ lat, lon, origin } | null] in the same order,
 * pending }`. A venue nobody has placed is looked up once on the server,
 * behind the answer; `pending` says whether asking again may find more.
 */
export function locateVenues(venues) {
  return request('/venues/locate', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ venues }),
  });
}
