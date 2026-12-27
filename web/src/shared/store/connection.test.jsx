/**
 * Being offline and coming back (review, Dec 24 2026): the "Updated 2 h ago" line stays while
 * the screen is old, a screen is read again once, the clock ignores a slow answer, two timers
 * can share a name, and an unknown viewer is asked for again.
 */
import { act, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { apiFetch } from '../api.js';
import ConnectionBanner from '../ConnectionBanner.jsx';
import { getViewer, keepAskingWho, setViewer } from '../viewer.js';
import { __testing as clockTesting, clockOffset, noteServerTime } from './clock.js';
import { __testing as copiesTesting, rememberCopy } from './copies.js';
import { __testing as statusTesting, connection, notePageLeft, useBackOnline } from './status.js';
import { __testing as timerTesting, allTimers, startTimer } from './timers.js';

const json = (body, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });

beforeEach(() => { statusTesting.reset(); copiesTesting.reset(); clockTesting.reset(); timerTesting.reset(); localStorage.clear(); });
afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks(); });

const offline = () => { global.fetch = vi.fn(async () => { throw new TypeError('Load failed'); }); };

describe('a screen drawn from this device’s copy', () => {
  it('still says so after another read is answered, and is read again once', async () => {
    rememberCopy('/api/trip/plan', { stops: 3 }, Date.now());
    const reload = vi.fn();
    function Screen() { useBackOnline(reload); return <ConnectionBanner />; }
    render(<Screen />);
    offline();
    await act(async () => { await apiFetch('/api/trip/plan'); });
    expect(connection().savedAt).not.toBeNull();
    // The bell's own read works again: the trip on screen is still the old one.
    global.fetch = vi.fn(async () => json({ items: [] }));
    await act(async () => { await apiFetch('/api/attention'); });
    expect(connection()).toMatchObject({ reached: true });
    expect(connection().savedAt).not.toBeNull();
    expect(screen.getByRole('button', { name: 'Refresh' })).toBeTruthy();
    await act(async () => { await apiFetch('/api/attention'); });
    expect(reload).toHaveBeenCalledTimes(1);
    // Its own address answered live: nothing on screen is old.
    global.fetch = vi.fn(async () => json({ stops: 4 }));
    await act(async () => { await apiFetch('/api/trip/plan'); });
    expect(connection().savedAt).toBeNull();
  });

  it('leaving the page drops the line with it', async () => {
    rememberCopy('/api/trip/plan', {}, Date.now());
    offline();
    await apiFetch('/api/trip/plan');
    notePageLeft();
    expect(connection().savedAt).toBeNull();
  });

  it('a gateway’s error page and a read that hangs use the copy; the app’s own 503 does not', async () => {
    rememberCopy('/api/trip/plan', { stops: 3 }, Date.now());
    global.fetch = vi.fn(async () => new Response('<html>down</html>', { status: 521, headers: { 'Content-Type': 'text/html' } }));
    expect((await apiFetch('/api/trip/plan')).headers.get('X-Served-From')).toBe('device');
    global.fetch = vi.fn(async () => json({ detail: 'busy' }, 503));
    expect((await apiFetch('/api/trip/plan')).status).toBe(503);
    vi.useFakeTimers();
    global.fetch = vi.fn(() => new Promise(() => {}));
    const asked = apiFetch('/api/trip/plan');
    await vi.advanceTimersByTimeAsync(15000);
    expect((await asked).headers.get('X-Served-From')).toBe('device');
  });
});

describe('the clock', () => {
  it('a slow answer that agrees moves nothing; one that disagrees by more than its doubt is taken', () => {
    const at = Date.parse('2026-12-24T12:00:00Z');
    const stamp = (ms) => new Date(at + ms).toISOString();
    noteServerTime(stamp(100), at, at + 200);
    expect(clockOffset()).toBe(0);
    noteServerTime(stamp(9000), at + 4000, at + 10000);     // 6 s there and back, 2 s off its middle
    expect(clockOffset()).toBe(0);
    noteServerTime(stamp(80000), at + 14000, at + 20000);   // the phone's own clock was changed
    expect(clockOffset()).toBe(63000);
  });
});

describe('two timers with one name', () => {
  it('another length is another timer, named by it; a double tap is one', () => {
    global.fetch = vi.fn(async () => json({}));
    startTimer({ name: 'Rest', seconds: 300 });
    startTimer({ name: 'Rest', seconds: 300 });
    startTimer({ name: 'Rest', seconds: 1200 });
    startTimer({ name: 'Rest', seconds: 1200 });
    expect(allTimers().map((t) => t.name)).toEqual(['Rest', 'Rest (20 min)']);
  });
});

describe('who this is, on a phone opened with no connection', () => {
  it('is asked again when the connection is back', async () => {
    setViewer({ ...getViewer(), known: false });
    const fetchMe = vi.fn().mockResolvedValueOnce(null)
      .mockResolvedValue({ person: 'owner', owner_name: 'Robin', sections: ['today'] });
    const stop = keepAskingWho({ fetchMe }, { waits: [] });
    await vi.waitFor(() => expect(fetchMe).toHaveBeenCalled());
    await new Promise((ok) => { setTimeout(ok, 0); });
    await act(async () => { window.dispatchEvent(new Event('online')); await new Promise((ok) => { setTimeout(ok, 0); }); });
    await vi.waitFor(() => expect(getViewer().known).toBe(true));
    stop();
  });
});
