/**
 * The client data layer (phase 2.4): the server-corrected clock, the API
 * client's offline copy and sign-in signal, and the stream from the server.
 */
import { act, render, renderHook, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { apiFetch, clientFor } from '../api.js';
import ConnectionBanner, { agoLabel } from '../ConnectionBanner.jsx';
import { KEEP_MS, MAX_COPIES, __testing as copiesTesting, recallCopy, rememberCopy, stopSaving } from './copies.js';
import { __testing as clockTesting, clockOffset, noteServerTime, now, useNow } from './clock.js';
import { connection } from './status.js';
import { __testing as eventsTesting, startEvents } from './events.js';

const json = (body, status = 200) => ({
  ok: status >= 200 && status < 300, status, statusText: '',
  headers: { get: () => 'application/json' },
  json: async () => body,
  clone() { return this; },
});

afterEach(() => {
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

/** The stream the app opens, driven by hand. */
class Stream {
  static open = [];
  constructor(url) { this.url = url; this.on = {}; this.closed = false; Stream.open.push(this); }
  addEventListener(type, fn) { this.on[type] = fn; }
  say(type, data) { this.on[type]({ data: typeof data === 'string' ? data : JSON.stringify(data) }); }
  close() { this.closed = true; }
}

describe('the stream from the server', () => {
  let visibility;
  const show = (state) => { visibility = state; document.dispatchEvent(new Event('visibilitychange')); };

  beforeEach(() => {
    visibility = 'visible';
    Stream.open = [];
    vi.stubGlobal('EventSource', Stream);
    vi.spyOn(document, 'visibilityState', 'get').mockImplementation(() => visibility);
    global.fetch = vi.fn(async () => json({ items: [] }));
  });
  afterEach(() => {
    eventsTesting.reset();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it('corrects the clock by the first greeting, and only the first', () => {
    vi.useFakeTimers({ now: new Date('2026-12-28T15:00:00Z') });
    startEvents();
    const [stream] = Stream.open;
    expect(stream.url).toBe('/api/events');
    vi.advanceTimersByTime(400);
    stream.say('hello', { now: '2026-12-28T15:01:00.200Z' });
    expect(clockOffset()).toBe(60000);
    stream.say('hello', { now: '2026-12-28T16:00:00.000Z' });
    expect(clockOffset()).toBe(60000);
  });

  it('hands a page sent from another device to the app, and ignores what it cannot read', () => {
    const got = [];
    const listen = (e) => got.push(e.detail);
    window.addEventListener('superapp:handoff', listen);
    startEvents();
    Stream.open[0].say('hello', 'not json');
    Stream.open[0].say('handoff', 'not json');
    Stream.open[0].say('handoff', { path: '/trip', title: 'Mexico City' });
    window.removeEventListener('superapp:handoff', listen);
    expect(got).toEqual([{ path: '/trip', title: 'Mexico City' }]);
    expect(clockOffset()).toBe(0);
  });

  it('closes when the app is hidden; back in front, opens again and asks for the bell', async () => {
    startEvents();
    show('hidden');
    expect(Stream.open[0].closed).toBe(true);
    expect(global.fetch).not.toHaveBeenCalled();
    show('visible');
    expect(Stream.open).toHaveLength(2);
    await waitFor(() => expect(global.fetch.mock.calls.map((c) => c[0])).toEqual(['/api/attention']));
  });

  it('a dropped stream is tried again half a minute later, and once at a time', () => {
    vi.useFakeTimers();
    startEvents();
    Stream.open[0].onerror();
    expect(Stream.open[0].closed).toBe(true);
    vi.advanceTimersByTime(29000);
    expect(Stream.open).toHaveLength(1);
    window.dispatchEvent(new Event('online'));
    expect(Stream.open).toHaveLength(2);
    vi.advanceTimersByTime(60000);
    expect(Stream.open).toHaveLength(2);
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
