import { apiFetch } from '../api.js';
import { askToPersist, queryClient, restoreCache } from './client.js';
import { refreshAttention } from './attention.js';
import { noteServerTime } from './clock.js';

/**
 * Keeping this device's copy of the mirror current (phase 2.4; docs/
 * ARCHITECTURE.md §2, Client sync).
 *
 * iOS runs no background code for a web app, so the copy catches up when
 * the app can: on launch, when it comes back to the foreground, and when the
 * network comes back. While the app is open and visible, `/api/events` says
 * when something changed, and the copy catches up then too. Each catch-up
 * asks `/api/sync` for what changed since the last change number it holds,
 * notes the server's clock for `useNow()`, and then sends any edits made
 * while offline (`resumePausedMutations`).
 *
 * The copy is `['mirror']` in the query cache: `{seq, rows: {page_id: row}, scope}`.
 */

export const MIRROR = ['mirror'];
const MAX_PAGES = 50;                       // 50 × 2,000 rows: a whole mirror on a first launch
const RETRY_EVENTS_MS = 30 * 1000;

export function mirrorState() {
  return queryClient.getQueryData(MIRROR) || { seq: 0, rows: {} };
}

/** Rows from one source, by its data source id, for a screen to read. */
export function mirrorRows(dataSource) {
  return Object.values(mirrorState().rows).filter((r) => r.data_source === dataSource);
}

let running = null;

/** Catch up once. Concurrent calls share one run. Never rejects. */
export function syncMirror() {
  if (!running) {
    running = catchUp().finally(() => { running = null; });
  }
  return running;
}

async function catchUp() {
  let state = mirrorState();
  try {
    for (let page = 0; page < MAX_PAGES; page += 1) {
      const sent = Date.now();
      const response = await apiFetch(`/api/sync?since=${state.seq}`, {}, { keep: false });
      if (!response.ok) return { ok: false, status: response.status };
      const body = await response.json();
      noteServerTime(body.now, sent);
      // What this reader may hold (the partner's sources and rules; null for the
      // owner). A copy held under another scope is dropped and read again from
      // the start, so a row that is no longer hers does not stay on her phone.
      const scope = body.scope ?? null;
      if ((state.scope ?? null) !== scope && (state.seq || Object.keys(state.rows).length)) {
        state = { seq: 0, rows: {}, scope };
        queryClient.setQueryData(MIRROR, state);
        continue;
      }
      const rows = { ...state.rows };
      for (const row of body.rows || []) {
        if (row.deleted) delete rows[row.page_id];
        else rows[row.page_id] = { page_id: row.page_id, data_source: row.data_source, seq: row.seq, props: row.props };
      }
      state = { seq: body.next, rows, scope };
      queryClient.setQueryData(MIRROR, state);
      if (!body.more) break;
    }
  } catch {
    // Offline: the copy stays as it was, and edits stay paused.
    return { ok: false, offline: true };
  }
  await queryClient.resumePausedMutations().catch(() => {});
  // A change may settle or raise something that needs the owner.
  refreshAttention();
  return { ok: true, seq: state.seq };
}

let events = null;
let retry = null;

function listen() {
  if (events || typeof EventSource === 'undefined') return;
  events = new EventSource('/api/events');
  const onChange = (message) => {
    try {
      const { seq } = JSON.parse(message.data);
      if (seq > mirrorState().seq) syncMirror();
    } catch {
      // A malformed event is ignored; the next catch-up corrects anything.
    }
  };
  events.addEventListener('hello', onChange);
  events.addEventListener('change', onChange);
  events.addEventListener('handoff', (message) => {
    try {
      const detail = JSON.parse(message.data);
      globalThis.dispatchEvent?.(new CustomEvent('superapp:handoff', { detail }));
    } catch {
      // Ignore malformed handoff events.
    }
  });
  // A dropped stream (a signed-out session, a deploy) is not retried in a
  // tight loop: close it, and try again in a while or on the next foreground.
  events.onerror = () => {
    stopListening();
    clearTimeout(retry);
    retry = setTimeout(() => { if (visible()) listen(); }, RETRY_EVENTS_MS);
  };
}

function stopListening() {
  if (events) events.close();
  events = null;
}

function visible() {
  return typeof document === 'undefined' || document.visibilityState !== 'hidden';
}

/** Start keeping the copy current: the mirror's saved copy first, then the
 * catch-up. Called once, after the first paint (main.jsx). */
export async function startSync() {
  await restoreCache();
  askToPersist();
  syncMirror();
  if (visible()) listen();
  document.addEventListener('visibilitychange', () => {
    if (visible()) {
      syncMirror();
      listen();
    } else {
      stopListening();
    }
  });
  window.addEventListener('online', () => { syncMirror(); });
}

export const __testing = {
  reset() {
    stopListening();
    clearTimeout(retry);
    running = null;
  },
};
