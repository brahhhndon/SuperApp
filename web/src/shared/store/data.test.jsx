/**
 * The client data layer (phase 2.4): the server-corrected clock, the API
 * client's offline copy and sign-in signal, the mirror sync, and edits that
 * are optimistic, pausable offline and undoable.
 */
import { act, render, renderHook, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClientProvider, onlineManager } from '@tanstack/react-query';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { apiFetch, clientFor } from '../api.js';
import ConnectionBanner, { agoLabel } from '../ConnectionBanner.jsx';
import { queryClient, restoreCache } from './client.js';
import { KEEP_MS, MAX_COPIES, __testing as copiesTesting, recallCopy, rememberCopy, stopSaving } from './copies.js';
import { __testing as clockTesting, clockOffset, noteServerTime, now, useNow } from './clock.js';
import { connection } from './status.js';
import { MIRROR, __testing as syncTesting, mirrorState, syncMirror } from './sync.js';
import { undoEdit, useMirrorEdit } from './mutations.js';

const json = (body, status = 200) => ({
  ok: status >= 200 && status < 300, status, statusText: '',
  headers: { get: () => 'application/json' },
  json: async () => body,
  clone() { return this; },
});

afterEach(() => {
  syncTesting.reset();
  onlineManager.setOnline(true);
  vi.useRealTimers();
});

describe('the clock', () => {
  it('learns the server offset from a timestamp, halving the round trip', () => {
    // The clock held still: read twice, a real one can tick a millisecond
    // between the reads (CI on PR #96, 2026-11-03: 60199 for 60200).
    vi.useFakeTimers({ now: new Date('2026-11-03T21:00:00Z') });
    const sent = Date.now() - 400;
    noteServerTime(new Date(Date.now() + 60000).toISOString(), sent, Date.now());
    // 60 s ahead, measured from the middle of a 400 ms round trip.
    expect(clockOffset()).toBe(60000 + 200);
    expect(now() - Date.now()).toBe(clockOffset());
  });

  it('ignores a timestamp it cannot read', () => {
    noteServerTime('not a date', Date.now());
    expect(clockOffset()).toBe(0);
  });

  it('never learns the time from a stamp no newer than one it already has', () => {
    // A replayed answer (an offline copy) carries the server's time when it was
    // saved: learning from it set the clock back, and the Launch pad's countdown
    // went round again (review, 2026-11-15).
    vi.useFakeTimers({ now: new Date('2026-11-15T15:00:00Z') });
    clockTesting.reset();
    noteServerTime('2026-11-15T15:00:00.000Z', Date.now(), Date.now());
    expect(clockOffset()).toBe(0);
    vi.advanceTimersByTime(30000);
    noteServerTime('2026-11-15T15:00:00.000Z', Date.now(), Date.now());
    expect(clockOffset()).toBe(0);
    noteServerTime('2026-11-15T15:00:31.000Z', Date.now(), Date.now());
    expect(clockOffset()).toBe(1000);
    clockTesting.reset();
  });

  it('ticks while something reads it, and stops when nothing does', () => {
    vi.useFakeTimers();
    const { result, unmount } = renderHook(() => useNow());
    const first = result.current;
    act(() => { vi.advanceTimersByTime(3000); });
    expect(result.current - first).toBe(3000);
    expect(clockTesting.running()).toBe(true);
    unmount();
    expect(clockTesting.running()).toBe(false);
  });

  it('rounds to the minute when asked, re-rendering only when it moves', () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-10-22T20:00:10Z'));
    let renders = 0;
    const { result } = renderHook(() => { renders += 1; return useNow({ every: 60000 }); });
    const before = renders;
    act(() => { vi.advanceTimersByTime(30000); });
    expect(renders).toBe(before);
    expect(result.current).toBe(Date.parse('2026-10-22T20:00:00Z'));
    act(() => { vi.advanceTimersByTime(30000); });
    expect(result.current).toBe(Date.parse('2026-10-22T20:01:00Z'));
  });
});

describe('the API client', () => {
  it('sends the header and credentials Cloudflare Access needs to answer 401', async () => {
    global.fetch = vi.fn(async () => json({}));
    await apiFetch('/api/x', { method: 'POST' });
    expect(global.fetch.mock.calls[0][1]).toMatchObject({
      headers: { 'X-Requested-With': 'XMLHttpRequest' }, credentials: 'same-origin', method: 'POST' });
  });

  it('a 401 raises the signed-out banner; a good answer clears it', async () => {
    global.fetch = vi.fn(async () => json({ detail: 'nope' }, 401));
    await expect(clientFor('trip').get('/plan')).rejects.toThrow();
    expect(connection().signedOut).toBe(true);
    global.fetch = vi.fn(async () => json({ ok: 1 }));
    await clientFor('trip').get('/plan');
    expect(connection().signedOut).toBe(false);
  });

  it('offline, a read it has made before comes from the device, and says how old', async () => {
    global.fetch = vi.fn(async () => json({ stops: 3 }));
    await clientFor('trip').get('/plan', { params: { today: '2026-10-25' } });
    await waitFor(() => expect(recallCopy('/api/trip/plan?today=2026-10-25')).not.toBeNull());
    global.fetch = vi.fn(async () => { throw new TypeError('Load failed'); });
    expect(await clientFor('trip').get('/plan', { params: { today: '2026-10-25' } })).toEqual({ stops: 3 });
    expect(connection().savedAt).toBeGreaterThan(0);
  });

  it('offline, a copy comes back without the server time it was saved with', async () => {
    // Nothing may learn the clock from a replay: its `server_now` is the past.
    global.fetch = vi.fn(async () => ({ ...json(null), text: async () => '{"entries":[],"server_now":"2026-11-15T14:59:05.000Z"}' }));
    await (await apiFetch('/api/dining/launchpad/upcoming?limit=10')).text();
    global.fetch = vi.fn(async () => { throw new TypeError('Load failed'); });
    const replay = await apiFetch('/api/dining/launchpad/upcoming?limit=10');
    expect(replay.headers.get('X-Served-From')).toBe('device');
    expect(JSON.parse(await replay.text())).toEqual({ entries: [] });
    // The saved copy itself keeps it.
    expect(recallCopy('/api/dining/launchpad/upcoming?limit=10').data.server_now).toBe('2026-11-15T14:59:05.000Z');
  });

  it('a read taken as text (Date Night) is kept too, and comes back as the same text', async () => {
    global.fetch = vi.fn(async () => ({ ...json(null), text: async () => '{"rows":[1]}' }));
    expect(await (await apiFetch('/api/dining/restaurants')).text()).toBe('{"rows":[1]}');
    expect(recallCopy('/api/dining/restaurants').data).toEqual({ rows: [1] });
    global.fetch = vi.fn(async () => { throw new TypeError('Load failed'); });
    expect(await (await apiFetch('/api/dining/restaurants')).text()).toBe('{"rows":[1]}');
  });

  it('offline, a read it never made, or any write, fails as it did', async () => {
    global.fetch = vi.fn(async () => { throw new TypeError('Load failed'); });
    // In plain words, not the browser's ("Load failed" is Safari's).
    await expect(clientFor('trip').get('/never')).rejects.toThrow('No connection, and this device has no saved copy');
    await expect(clientFor('trip').post('/x', {})).rejects.toThrow('No connection. Try again when you’re back online.');
    expect(connection().savedAt).toBeNull();
  });

  it('an error the server returned is its answer, not a reason to show the copy', async () => {
    global.fetch = vi.fn(async () => json({ stops: 3 }));
    await clientFor('trip').get('/plan');
    global.fetch = vi.fn(async () => json({ detail: 'boom' }, 500));
    await expect(clientFor('trip').get('/plan')).rejects.toThrow('boom');
  });

  it('a canceled read is not answered from the copy', async () => {
    global.fetch = vi.fn(async () => json({ q: 1 }));
    await (await apiFetch('/api/search?q=a')).json();
    await waitFor(() => expect(recallCopy('/api/search?q=a')).not.toBeNull());
    global.fetch = vi.fn(async () => { throw Object.assign(new Error('aborted'), { name: 'AbortError' }); });
    await expect(apiFetch('/api/search?q=a')).rejects.toThrow('aborted');
  });
});

describe('the banner', () => {
  it('says how old the copy is', () => {
    const at = Date.parse('2026-10-22T18:00:00Z');
    expect(agoLabel(at, at + 30 * 1000)).toBe('just now');
    expect(agoLabel(at, at + 5 * 60000)).toBe('5 min ago');
    expect(agoLabel(at, at + 125 * 60000)).toBe('2 h ago');
    expect(agoLabel(at, at + 26 * 3600000)).toBe('yesterday');
    expect(agoLabel(at, at + 3 * 86400000)).toBe('3 days ago');
  });

  it('offers a way back in when signed out, by loading the page again, on an address with a #tab too', async () => {
    // Assigning the address it already has only jumps to the #tab: nothing happened.
    global.fetch = vi.fn(async () => json({}, 401));
    const reload = vi.fn();
    vi.spyOn(window, 'location', 'get').mockReturnValue({ ...window.location, reload, href: 'https://app.test/trip#plan' });
    render(<ConnectionBanner />);
    await act(async () => { await apiFetch('/api/trip/plan'); });
    await userEvent.click(screen.getByRole('button', { name: 'Sign in again' }));
    expect(reload).toHaveBeenCalledTimes(1);
  });

  it('shows nothing while all is well', () => {
    const { container } = render(<ConnectionBanner />);
    expect(container).toBeEmptyDOMElement();
  });
});

const PAGE = 'page-1';
const row = (props, seq = 1) => ({ page_id: PAGE, data_source: 'ds', seq, deleted: false, props });

describe('the mirror on the device', () => {
  it('catches up page by page, drops tombstones, and notes the server clock', async () => {
    const pages = [
      { rows: [row({ Name: 'Contramar' }), { ...row(null, 2), page_id: 'gone', props: { Name: 'x' } }], next: 2, more: true },
      { rows: [{ page_id: 'gone', data_source: 'ds', seq: 3, deleted: true, props: null }], next: 3, more: false },
    ];
    global.fetch = vi.fn(async () => json({ ...pages.shift(), latest: 3,
      now: new Date(Date.now() + 5000).toISOString() }));
    await syncMirror();
    expect(global.fetch.mock.calls.map((c) => c[0]).filter((u) => u.startsWith('/api/sync'))).toEqual(
      ['/api/sync?since=0', '/api/sync?since=2']);
    expect(Object.keys(mirrorState().rows)).toEqual([PAGE]);
    expect(mirrorState().seq).toBe(3);
    expect(clockOffset()).toBeGreaterThan(4000);
    // Its answers are the mirror, not a page to keep as a GET copy.
    expect(recallCopy('/api/sync?since=0')).toBeNull();
  });

  it('offline, keeps what it had', async () => {
    queryClient.setQueryData(MIRROR, { seq: 5, rows: { [PAGE]: row({ Name: 'Contramar' }, 5) } });
    global.fetch = vi.fn(async () => { throw new TypeError('offline'); });
    expect((await syncMirror()).offline).toBe(true);
    expect(mirrorState().seq).toBe(5);
  });

  it('drops a copy held under another scope and reads again from the start', async () => {
    // The partner's sources or rules moved (a trip made private): nothing of the old copy stays.
    queryClient.setQueryData(MIRROR, { seq: 9, rows: { kept: row({ Name: 'Private trip stop' }, 9) }, scope: 'old' });
    const answers = [
      { rows: [], next: 9, latest: 4, more: false, scope: 'new' },
      { rows: [row({ Name: 'Contramar' }, 4)], next: 4, latest: 4, more: false, scope: 'new' },
    ];
    global.fetch = vi.fn(async () => json({ ...answers.shift(), now: new Date().toISOString() }));
    await syncMirror();
    expect(global.fetch.mock.calls.map((c) => c[0]).filter((u) => u.startsWith('/api/sync'))).toEqual(
      ['/api/sync?since=9', '/api/sync?since=0']);
    expect(Object.keys(mirrorState().rows)).toEqual([PAGE]);
    expect(mirrorState()).toMatchObject({ seq: 4, scope: 'new' });
  });

  it("keeps the owner's copy, which has no scope, as it is", async () => {
    queryClient.setQueryData(MIRROR, { seq: 5, rows: { [PAGE]: row({ Name: 'Contramar' }, 5) } });
    global.fetch = vi.fn(async () => json({ rows: [], next: 5, latest: 5, more: false, scope: null,
      now: new Date().toISOString() }));
    await syncMirror();
    expect(global.fetch.mock.calls.map((c) => c[0]).filter((u) => u.startsWith('/api/sync'))).toEqual(
      ['/api/sync?since=5']);
    expect(mirrorState()).toMatchObject({ seq: 5, scope: null });
    expect(Object.keys(mirrorState().rows)).toEqual([PAGE]);
  });

  it('restoring never fails the launch', async () => {
    await expect(restoreCache({ timeoutMs: 10 })).resolves.toBeTypeOf('function');
  });
});

describe('editing a mirrored row', () => {
  const wrapper = ({ children }) => <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>;

  beforeEach(() => {
    queryClient.setQueryData(MIRROR, { seq: 1, rows: { [PAGE]: row({ Name: 'Contramar', Status: 'Want to go' }) } });
  });

  it('shows the edit at once, pending, and sends it with a fixed key', async () => {
    let release;
    global.fetch = vi.fn((url) => (url === '/api/mutations'
      ? new Promise((resolve) => { release = () => resolve(json({ entry: { id: 'e1' }, seq: 2 })); })
      : Promise.resolve(json({ rows: [], next: 1, more: false, now: new Date().toISOString() }))));
    const { result } = renderHook(() => useMirrorEdit(), { wrapper });
    act(() => { result.current.mutate({ pageId: PAGE, patch: { Status: 'Booked' } }); });
    await waitFor(() => expect(mirrorState().rows[PAGE].props.Status).toBe('Booked'));
    expect(mirrorState().rows[PAGE].pending).toBe(true);
    release();
    await waitFor(() => expect(mirrorState().rows[PAGE].pending).toBe(false));
    const body = JSON.parse(global.fetch.mock.calls.find((c) => c[0] === '/api/mutations')[1].body);
    expect(body).toMatchObject({ page_id: PAGE, patch: { Status: 'Booked' }, base_seq: 1 });
    expect(body.idem_key).toBeTruthy();
  });

  it('a refused edit is put back', async () => {
    global.fetch = vi.fn(async () => json({ detail: '"Rating" cannot be edited' }, 422));
    const { result } = renderHook(() => useMirrorEdit(), { wrapper });
    act(() => { result.current.mutate({ pageId: PAGE, patch: { Status: 'Booked' } }); });
    await waitFor(() => expect(result.current.isError).toBe(true));
    expect(mirrorState().rows[PAGE].props.Status).toBe('Want to go');
  });

  it('offline, it waits, and goes once the connection is back, as the same edit', async () => {
    onlineManager.setOnline(false);
    global.fetch = vi.fn(async (url) => (url === '/api/mutations'
      ? json({ entry: { id: 'e1' }, seq: 2 })
      : json({ rows: [], next: 1, more: false, now: new Date().toISOString() })));
    const { result } = renderHook(() => useMirrorEdit(), { wrapper });
    act(() => { result.current.mutate({ pageId: PAGE, patch: { Status: 'Booked' } }); });
    await waitFor(() => expect(result.current.isPaused).toBe(true));
    expect(mirrorState().rows[PAGE].props.Status).toBe('Booked');
    expect(global.fetch).not.toHaveBeenCalled();
    onlineManager.setOnline(true);
    await act(async () => { await syncMirror(); });
    await waitFor(() => expect(global.fetch.mock.calls.filter((c) => c[0] === '/api/mutations')).toHaveLength(1));
  });

  it('undo goes to the server and then catches up', async () => {
    global.fetch = vi.fn(async (url) => (url.startsWith('/api/undo/')
      ? json({ undone: 'cancelled' })
      : json({ rows: [], next: 1, more: false, now: new Date().toISOString() })));
    expect(await undoEdit('e1')).toEqual({ undone: 'cancelled' });
    expect(global.fetch.mock.calls[0][0]).toBe('/api/undo/e1');
    expect(global.fetch.mock.calls[1][0]).toBe('/api/sync?since=1');
  });
});

describe('what the device keeps', () => {
  it('stops, before a reload as someone else, holding the copies it had', () => {
    rememberCopy('/api/career/profile', { his: true });
    stopSaving();
    expect(recallCopy('/api/career/profile')).toBeNull();
    copiesTesting.reset();
  });

  it('a copy goes a week after it was saved', () => {
    rememberCopy('/api/trip/plan', { stops: 3 }, 0);
    expect(recallCopy('/api/trip/plan', KEEP_MS - 1)).toEqual({ data: { stops: 3 }, at: 0 });
    expect(recallCopy('/api/trip/plan', KEEP_MS + 1)).toBeNull();
  });

  it('keeps no more than the most recent few hundred', () => {
    for (let i = 0; i < MAX_COPIES + 20; i += 1) rememberCopy(`/api/trip/nearby?lat=${i}`, {}, 1000 + i);
    expect(copiesTesting.size()).toBe(MAX_COPIES);
    expect(recallCopy('/api/trip/nearby?lat=0', 2000)).toBeNull();          // the oldest went
    expect(recallCopy(`/api/trip/nearby?lat=${MAX_COPIES + 19}`, 2000)).not.toBeNull();
  });
});
