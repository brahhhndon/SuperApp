/**
 * NYC Today's filters, view and open event in the address (CLAUDE.md rule 7;
 * docs/specs/nyc-today.md: "Filter state lives in the URL", acceptance:
 * "Filter state round-trips through the URL (reload restores it)").
 *
 * Short keys, each written only when it differs from the default, so a plain
 * visit stays `/city` and a shared link reads: `?d=2026-11-20&c=Music&free=1&view=map`.
 * Keys this file doesn't own (`following`) are left as they are.
 *
 *   d      the day (omitted for today)           wk     1: the weekend from `d`
 *   b      borough (omitted for the default)     n, z   neighborhoods, zips
 *   c      categories                            t      times of day
 *   free, paid, out, in                          q      the search words
 *   sort   omitted for best                      view   split or map (omitted for list)
 *   bbox   w,s,e,n map bounds                    muted  sources hidden
 *   ev     the event open on the map
 */

import { SORT_MODES, addDays, todayIso } from './lib.js';

export const VIEWS = ['list', 'split', 'map'];
const OWN = ['d', 'wk', 'b', 'n', 'z', 'c', 't', 'free', 'paid', 'out', 'in', 'q', 'sort', 'view', 'bbox', 'bf', 'muted', 'ev'];
const ISO = /^\d{4}-\d{2}-\d{2}$/;
const LIST_LIMIT = 40;

const list = (params, key) => (params.get(key) || '')
  .split(',').map((s) => s.trim()).filter(Boolean).slice(0, LIST_LIMIT);
const joined = (set) => [...set].sort().join(',');
const round4 = (n) => Number(n.toFixed(4));

function parseBbox(raw) {
  if (!raw) return null;
  const parts = String(raw).split(',').map((s) => s.trim());
  if (parts.length !== 4 || parts.some((p) => p === '')) return null;
  const nums = parts.map(Number);
  if (!nums.every(Number.isFinite)) return null;
  const [w, s, e, n] = nums;
  if (w < -180 || e > 180 || s < -90 || n > 90 || w >= e || s >= n) return null;
  return nums.map(round4);
}

/**
 * What the address says, laid over `initial` (the page's own defaults).
 * Returns { state, sort, view, bbox, muted, open }. Anything unreadable is ignored:
 * a mistyped link opens the page as usual rather than an empty one, and a day
 * already past opens today.
 */
export function fromSearch(search, initial, { today = todayIso(), isDesktop = true, isPhone = false } = {}) {
  let params;
  try { params = new URLSearchParams(search || ''); } catch { params = new URLSearchParams(); }
  const state = { ...initial };
  const d = params.get('d') || '';
  const wk = params.get('wk') === '1';
  // A weekend starts on a Friday that may be behind us on a Sunday.
  if (ISO.test(d) && (d >= today || (wk && d >= addDays(today, -3)))) {
    state.date = d;
    state.isWeekend = wk;
  }
  const b = (params.get('b') || '').toLowerCase();
  if (/^[a-z-]{2,30}$/.test(b)) state.borough = b;
  state.neighborhoods = new Set(list(params, 'n'));
  state.zips = state.neighborhoods.size ? new Set(list(params, 'z').filter((z) => /^\d{5}$/.test(z))) : new Set();
  state.categories = new Set(list(params, 'c'));
  state.times = new Set(list(params, 't'));
  state.freeOnly = params.get('free') === '1';
  state.paidOnly = !state.freeOnly && params.get('paid') === '1';
  state.outdoorOnly = params.get('out') === '1';
  state.indoorOnly = !state.outdoorOnly && params.get('in') === '1';
  state.query = (params.get('q') || '').slice(0, 200);
  const sort = SORT_MODES.includes(params.get('sort')) ? params.get('sort') : 'best';
  const rawView = VIEWS.includes(params.get('view')) ? params.get('view') : 'list';
  const view = rawView === 'split' && !isDesktop ? (isPhone ? 'list' : 'map') : rawView;
  const onMap = view === 'map' || view === 'split';
  const bbox = onMap ? parseBbox(params.get('bbox')) : null;
  const filterByBounds = onMap && params.get('bf') === '1';
  const muted = new Set(list(params, 'muted'));
  const open = onMap ? (params.get('ev') || '').slice(0, 80) : '';
  return { state, sort, view, bbox, filterByBounds, muted, open };
}

/**
 * The query string (no `?`) for this state, keeping any key in `current`
 * that this file doesn't own. `defaultBorough` is the registry's.
 */
export function toSearch({
  state, sort = 'best', view = 'list', bbox = null, filterByBounds = false, muted = new Set(), open = '',
}, { current = '', today = todayIso(), defaultBorough = 'brooklyn' } = {}) {
  const params = new URLSearchParams(current || '');
  for (const key of OWN) params.delete(key);
  const set = (key, value) => { if (value) params.set(key, value); };
  if (state.isWeekend || state.date !== today) set('d', state.date);
  if (state.isWeekend) set('wk', '1');
  if (state.borough && state.borough !== defaultBorough) set('b', state.borough);
  set('n', joined(state.neighborhoods || []));
  if (state.neighborhoods?.size) set('z', joined(state.zips || []));
  set('c', joined(state.categories || []));
  set('t', joined(state.times || []));
  if (state.freeOnly) set('free', '1');
  if (state.paidOnly) set('paid', '1');
  if (state.outdoorOnly) set('out', '1');
  if (state.indoorOnly) set('in', '1');
  set('q', (state.query || '').trim() ? state.query : '');
  if (sort !== 'best') set('sort', sort);
  if (view !== 'list') set('view', view);
  if (view !== 'list' && Array.isArray(bbox) && bbox.length === 4 && bbox.every(Number.isFinite)) {
    set('bbox', bbox.map(round4).join(','));
  }
  if (view !== 'list' && filterByBounds) set('bf', '1');
  set('muted', joined(muted));
  if (view !== 'list') set('ev', open);
  return params.toString();
}

/** Write the address without a history entry (filters are not places to go Back through). */
export function replaceSearch(query) {
  try {
    const { pathname, search, hash } = window.location;
    const next = query ? `?${query}` : '';
    if (next === search) return;
    window.history.replaceState(window.history.state, '', `${pathname}${next}${hash}`);
  } catch { /* the page still works; the address just doesn't follow */ }
}
