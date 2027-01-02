/**
 * The Launch pad on a phone (2026-11-14): at zero it must open the booking page
 * before anything that can throw (iOS and Android throw on `new Notification()`),
 * it keeps the screen on while it counts down, and the T−2 push's link
 * (`#launchpad?restaurant=12`) counts down to that restaurant.
 */
import { act, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../api.js', () => ({ default: { launchpadUpcoming: vi.fn() } }));
vi.mock('../../../shared/store/clock.js', () => ({
  noteServerTime: vi.fn(),
  now: () => globalThis.__now,
  useNow: () => globalThis.__now,
}));

import api from '../api.js';
import { noteServerTime } from '../../../shared/store/clock.js';
import Launchpad, { focusOf, openPage, pickNext, useWakeLock } from './Launchpad.jsx';

const entry = (over = {}) => ({
  restaurant_id: 1, restaurant_name: 'Torrisi', drop_at: '2026-12-01T10:00:00', drop_at_utc: '2026-12-01T15:00:00.000Z',
  drop_label: 'Tue Dec 1 at 10:00am', booking_url: 'https://resy.com/cities/ny/torrisi',
  target_labels: ['Thu Dec 31'], target_dates: ['2026-12-31'], ...over,
});

describe('which drop it counts down to', () => {
  it('reads the restaurant a push asked for', () => {
    expect(focusOf('#launchpad?restaurant=12')).toBe(12);
    expect(focusOf('#launchpad')).toBe(null);
  });

  it('is that restaurant’s soonest, else the soonest', () => {
    const list = [entry(), entry({ restaurant_id: 2, restaurant_name: 'Carbone', drop_at: '2026-12-02T10:00:00' })];
    expect(pickNext(list, 2).restaurant_name).toBe('Carbone');
    expect(pickNext(list, 9).restaurant_name).toBe('Torrisi');
    expect(pickNext(list, null).restaurant_name).toBe('Torrisi');
    expect(pickNext([], 2)).toBe(null);
  });
});

describe('at zero', () => {
  let href;
  const realLocation = window.location;

  beforeEach(() => {
    href = null;
    delete window.location;
    window.location = { hash: '', get href() { return href; }, set href(v) { href = v; } };
    globalThis.Notification = Object.assign(function Notification() { throw new TypeError('Illegal constructor'); },
      { permission: 'granted', requestPermission: vi.fn() });
  });

  afterEach(() => {
    window.location = realLocation;
    delete globalThis.Notification;
    vi.clearAllMocks();
  });

  it('opens the booking page even when the notification throws', async () => {
    globalThis.__now = Date.parse('2026-12-01T15:00:01Z');
    api.launchpadUpcoming.mockResolvedValue({ entries: [entry()], server_time: '2026-12-01T10:00:01',
      server_now: '2026-12-01T15:00:01.000Z' });
    await act(async () => { render(<Launchpad onClose={() => {}} />); });
    expect(href).toBe('https://resy.com/cities/ny/torrisi');
  });

  it('offers a plain link a tap opens, and counts down to the pushed restaurant', async () => {
    globalThis.__now = Date.parse('2026-12-01T14:58:00Z');
    api.launchpadUpcoming.mockResolvedValue({
      entries: [entry(), entry({ restaurant_id: 2, restaurant_name: 'Carbone', booking_url: 'https://resy.com/cities/ny/carbone',
        drop_at: '2026-12-01T10:30:00', drop_at_utc: '2026-12-01T15:30:00.000Z' })],
      server_time: '2026-12-01T09:58:00', server_now: '2026-12-01T14:58:00.000Z',
    });
    await act(async () => { render(<Launchpad route="#launchpad?restaurant=2" onClose={() => {}} />); });
    const link = screen.getByRole('link', { name: /Open Carbone's booking page/ });
    expect(link.getAttribute('href')).toBe('https://resy.com/cities/ny/carbone');
    expect(href).toBe(null);
    expect(screen.queryByText(/The release you opened/)).toBeNull();
  });

  it('says so when the release asked for is not there and the next one is shown', async () => {
    globalThis.__now = Date.parse('2026-12-01T14:58:00Z');
    api.launchpadUpcoming.mockResolvedValue({ entries: [entry()], server_time: '2026-12-01T09:58:00',
      server_now: '2026-12-01T14:58:00.000Z' });
    await act(async () => { render(<Launchpad route="#launchpad?restaurant=99" onClose={() => {}} />); });
    expect(screen.getByText(/The release you opened has passed or is no longer followed/)).toBeTruthy();
  });
});

describe('late, or in a hidden tab (review, 2026-11-15)', () => {
  let href;
  const realLocation = window.location;
  let beeps;

  beforeEach(() => {
    href = null;
    delete window.location;
    window.location = { hash: '', get href() { return href; }, set href(v) { href = v; } };
    beeps = 0;
    globalThis.AudioContext = function AudioContext() {
      beeps += 1;
      throw new Error('no audio here');
    };
    globalThis.Notification = Object.assign(vi.fn(), { permission: 'granted', requestPermission: vi.fn() });
  });

  afterEach(() => {
    window.location = realLocation;
    delete globalThis.AudioContext;
    delete globalThis.Notification;
    vi.useRealTimers();
    vi.clearAllMocks();
  });

  it('never jumps to the booking page long after the drop, and says why', async () => {
    // A phone locked at 9:58 and opened at 11:30: the drop is 90 minutes gone.
    globalThis.__now = Date.parse('2026-12-01T16:30:00Z');
    api.launchpadUpcoming.mockResolvedValue({ entries: [entry()], server_now: '2026-12-01T16:30:00.000Z' });
    await act(async () => { render(<Launchpad onClose={() => {}} />); });
    expect(href).toBeNull();
    expect(beeps).toBe(0);
    expect(globalThis.Notification).not.toHaveBeenCalled();
    expect(screen.getByRole('status').textContent).toMatch(/while this tab was asleep/);
  });

  it('still jumps a few seconds late, inside the minute', async () => {
    globalThis.__now = Date.parse('2026-12-01T15:00:45Z');
    api.launchpadUpcoming.mockResolvedValue({ entries: [entry()], server_now: '2026-12-01T15:00:45.000Z' });
    await act(async () => { render(<Launchpad onClose={() => {}} />); });
    expect(href).toBe('https://resy.com/cities/ny/torrisi');
  });

  it('jumps at the drop on a timer of its own, with no tick to re-render it', async () => {
    // The app's one-second tick stops in a hidden tab (useNow is frozen here).
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval'] });
    globalThis.__now = Date.parse('2026-12-01T14:59:50Z');
    api.launchpadUpcoming.mockResolvedValue({ entries: [entry()], server_now: '2026-12-01T14:59:50.000Z' });
    await act(async () => { render(<Launchpad onClose={() => {}} />); });
    expect(href).toBeNull();
    globalThis.__now = Date.parse('2026-12-01T15:00:00Z');
    await act(async () => { vi.advanceTimersByTime(10000); });
    expect(href).toBe('https://resy.com/cities/ny/torrisi');
  });

  it('looks again the moment the tab comes back', async () => {
    globalThis.__now = Date.parse('2026-12-01T14:59:50Z');
    api.launchpadUpcoming.mockResolvedValue({ entries: [entry()], server_now: '2026-12-01T14:59:50.000Z' });
    await act(async () => { render(<Launchpad onClose={() => {}} />); });
    globalThis.__now = Date.parse('2026-12-01T15:00:02Z');
    await act(async () => { document.dispatchEvent(new Event('visibilitychange')); });
    expect(href).toBe('https://resy.com/cities/ny/torrisi');
  });
});

describe('opening the page', () => {
  let href;
  const realLocation = window.location;
  beforeEach(() => {
    href = null;
    delete window.location;
    window.location = { hash: '', get href() { return href; }, set href(v) { href = v; } };
  });
  afterEach(() => { window.location = realLocation; });

  it('goes only to a web page', () => {
    // React refuses `javascript:` in an href; this assignment is not an href.
    expect(openPage('javascript:alert(document.cookie)')).toBe(false);
    expect(openPage('data:text/html,hi')).toBe(false);
    expect(openPage('not a url at all')).toBe(false);
    expect(openPage(undefined)).toBe(false);
    expect(href).toBeNull();
    expect(openPage('https://resy.com/cities/ny/torrisi')).toBe(true);
    expect(href).toBe('https://resy.com/cities/ny/torrisi');
  });
});

describe('the clock it counts by (2026-11-15)', () => {
  // The New York wall-clock fields read as a phone's own zone are off by the
  // zones' difference; these tests give them a value that is wrong on purpose.
  let href;
  const realLocation = window.location;

  beforeEach(() => {
    href = null;
    delete window.location;
    window.location = { hash: '', get href() { return href; }, set href(v) { href = v; } };
  });

  afterEach(() => {
    window.location = realLocation;
    vi.clearAllMocks();
  });

  it('learns the offset from the UTC instant, never the zoneless time', async () => {
    globalThis.__now = Date.parse('2026-12-01T14:00:00Z');
    api.launchpadUpcoming.mockResolvedValue({
      entries: [entry()], server_time: '2026-12-01T09:00:00', server_now: '2026-12-01T14:00:00.000Z' });
    await act(async () => { render(<Launchpad onClose={() => {}} />); });
    expect(noteServerTime).toHaveBeenCalledTimes(1);
    expect(noteServerTime.mock.calls[0][0]).toBe('2026-12-01T14:00:00.000Z');
  });

  it('says nothing to the clock when the server sends no UTC instant', async () => {
    globalThis.__now = Date.parse('2026-12-01T14:00:00Z');
    api.launchpadUpcoming.mockResolvedValue({ entries: [entry()], server_time: '2026-12-01T09:00:00' });
    await act(async () => { render(<Launchpad onClose={() => {}} />); });
    expect(noteServerTime).not.toHaveBeenCalled();
  });

  it('counts down to the drop as a UTC instant', async () => {
    // One second past the drop in UTC; the zoneless drop_at, read anywhere west
    // of UTC+14, is still hours ahead.
    globalThis.__now = Date.parse('2026-12-01T15:00:01Z');
    api.launchpadUpcoming.mockResolvedValue({
      entries: [entry({ drop_at: '2026-12-02T23:00:00' })], server_now: '2026-12-01T15:00:01.000Z' });
    await act(async () => { render(<Launchpad onClose={() => {}} />); });
    expect(href).toBe('https://resy.com/cities/ny/torrisi');
  });
  it('never opens the booking page for an answer with no UTC instant (the demo copy)', async () => {
    // 2026-11-15: NaN seconds is not "> 0", so an answer without drop_at_utc counted as open
    // and sent the page to Resy. Now it falls back to the zoneless drop_at, here a day ahead.
    globalThis.__now = Date.parse('2026-12-01T15:00:01Z');
    const { drop_at_utc: _gone, ...old } = entry({ drop_at: '2026-12-02T23:00:00' });
    api.launchpadUpcoming.mockResolvedValue({ entries: [old], server_time: '2026-12-01T10:00:01' });
    await act(async () => { render(<Launchpad onClose={() => {}} />); });
    expect(href).toBeNull();
  });

  it('never opens it when neither time parses', async () => {
    globalThis.__now = Date.parse('2026-12-01T15:00:01Z');
    api.launchpadUpcoming.mockResolvedValue({ entries: [entry({ drop_at: 'soon', drop_at_utc: undefined })] });
    await act(async () => { render(<Launchpad onClose={() => {}} />); });
    expect(href).toBeNull();
  });
});

describe('the screen stays on', () => {
  function Probe({ active, nav, doc }) {
    const held = useWakeLock(active, nav, doc);
    return <p>{held ? 'held' : 'not held'}</p>;
  }

  const fakeDoc = () => {
    const listeners = {};
    return {
      visibilityState: 'visible',
      addEventListener: (k, f) => { listeners[k] = f; },
      removeEventListener: (k) => { delete listeners[k]; },
      listeners,
    };
  };

  it('takes a wake lock while counting down and lets it go on leaving', async () => {
    const release = vi.fn();
    const nav = { wakeLock: { request: vi.fn().mockResolvedValue({ release, addEventListener: vi.fn() }) } };
    const doc = fakeDoc();
    let view;
    await act(async () => { view = render(<Probe active nav={nav} doc={doc} />); });
    expect(nav.wakeLock.request).toHaveBeenCalledWith('screen');
    expect(screen.getByText('held')).toBeTruthy();
    expect(doc.listeners.visibilitychange).toBeTypeOf('function');
    view.unmount();
    expect(release).toHaveBeenCalled();
    expect(doc.listeners.visibilitychange).toBeUndefined();
  });

  it('does nothing where the browser has none, or nothing is counting down', async () => {
    await act(async () => { render(<Probe active nav={{}} doc={fakeDoc()} />); });
    expect(screen.getByText('not held')).toBeTruthy();
    const nav = { wakeLock: { request: vi.fn() } };
    await act(async () => { render(<Probe active={false} nav={nav} doc={fakeDoc()} />); });
    expect(nav.wakeLock.request).not.toHaveBeenCalled();
  });
});
