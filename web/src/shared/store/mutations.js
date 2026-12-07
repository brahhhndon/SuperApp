import { useMutation } from '@tanstack/react-query';
import { apiFetch } from '../api.js';
import { queryClient } from './client.js';
import { MIRROR, mirrorState, syncMirror } from './sync.js';

/**
 * Editing a mirrored row from the app (phase 2.4; .claude/rules/components.md).
 *
 * An edit shows at once, marked pending, and goes to `/api/mutations`, which
 * holds it for its 8-second Undo window before Notion. Offline, the mutation
 * pauses, is kept on the device with the rest of the copy, and goes when the
 * connection is back (`syncMirror` resumes it). Its idempotency key is fixed
 * when the edit is made, so a resend after a dropped reply is the same edit.
 *
 *     const edit = useMirrorEdit();
 *     edit.mutate({ pageId, patch: { Status: 'Booked' } }, { onSuccess: ({ entry }) => offerUndo(entry.id) });
 *     undoEdit(entry.id);
 */

export const EDIT = ['mirror-edit'];

function key() {
  return globalThis.crypto?.randomUUID?.() || `${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

async function post(url, body) {
  const response = await apiFetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    const error = new Error((payload && payload.detail) || `${response.status} ${response.statusText}`);
    error.status = response.status;
    throw error;
  }
  return payload;
}

function setRow(pageId, change) {
  queryClient.setQueryData(MIRROR, (state = { seq: 0, rows: {} }) => {
    const row = state.rows[pageId];
    if (!row) return state;
    return { ...state, rows: { ...state.rows, [pageId]: change(row) } };
  });
}

// Defaults, not options on the hook: an edit paused offline is restored from
// the device's copy after a relaunch with no component to supply them, and
// TanStack finds its mutationFn here by key.
queryClient.setMutationDefaults(EDIT, {
  networkMode: 'online',
  mutationFn: ({ idemKey, pageId, patch, baseSeq }) =>
    post('/api/mutations', { idem_key: idemKey, page_id: pageId, patch, base_seq: baseSeq }),
  onMutate: async ({ pageId, patch }) => {
    const previous = mirrorState().rows[pageId];
    setRow(pageId, (row) => ({ ...row, props: { ...row.props, ...patch }, pending: true }));
    return { previous };
  },
  onError: (_error, { pageId }, context) => {
    // Refused by the server (a 4xx): the edit is not going, so put it back.
    if (context?.previous) setRow(pageId, () => context.previous);
  },
  onSuccess: (_result, { pageId }) => {
    setRow(pageId, (row) => ({ ...row, pending: false }));
    syncMirror();
  },
});

/** A mutation for edits; call `.mutate({pageId, patch})`. */
export function useMirrorEdit() {
  const mutation = useMutation({ mutationKey: EDIT }, queryClient);
  return {
    ...mutation,
    mutate: ({ pageId, patch }, options) => mutation.mutate(
      { idemKey: key(), pageId, patch, baseSeq: mirrorState().seq }, options),
  };
}

/** Undo an edit by its outbox id: before the push it never goes; after, the old value is sent back. */
export async function undoEdit(entryId) {
  const result = await post(`/api/undo/${encodeURIComponent(entryId)}`);
  await syncMirror();
  return result;
}
