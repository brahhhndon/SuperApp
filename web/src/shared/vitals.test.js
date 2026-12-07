import { afterEach, describe, expect, it, vi } from 'vitest';
import { _queue, _resetForTests, attributionOf, deviceClass, flush, report, reportTodayReady, routeOf } from './vitals.js';
import { _resetMarksForTests, markTodayReady } from './marks.js';

afterEach(() => { _resetForTests(); _resetMarksForTests(); });

const win = (fine, path = '/dining/restaurants') => ({
  location: { pathname: path },
  navigator: {},
  matchMedia: (q) => ({ matches: fine ? q.includes('fine') : q.includes('coarse') }),
});

describe('what a report holds', () => {
  it('the section, never the full URL, and the device class', () => {
    expect(routeOf('/dining/restaurants/42?x=1')).toBe('/dining');
    expect(routeOf('/')).toBe('/');
    expect(deviceClass(win(true))).toBe('computer');
    expect(deviceClass(win(false))).toBe('phone');
    report({ name: 'LCP', value: 1234.5, rating: 'good', navigationType: 'navigate' }, win(false));
    expect(_queue[0]).toMatchObject({ name: 'LCP', value: 1234.5, route: '/dining', device: 'phone', installed: false });
  });

  it('keeps the attribution short: what, and where the time went', () => {
    const a = attributionOf({ name: 'LCP', attribution: {
      target: 'span.grow', timeToFirstByte: 400.4, resourceLoadDelay: 0, elementRenderDelay: 1800.7, extra: 'x'.repeat(999) } });
    expect(JSON.parse(a)).toEqual({ target: 'span.grow', ttfb: 400, loadDelay: 0, renderDelay: 1801 });
    expect(attributionOf({ name: 'TTFB' })).toBe('');
  });
});

describe('sending', () => {
  it('one beacon carries the queue, and empties it', () => {
    report({ name: 'CLS', value: 0.01 }, win(true));
    report({ name: 'INP', value: 80 }, win(true));
    const sendBeacon = vi.fn(() => true);
    expect(flush({ sendBeacon })).toBe(true);
    expect(sendBeacon).toHaveBeenCalledTimes(1);
    expect(sendBeacon.mock.calls[0][0]).toBe('/api/vitals');
    expect(_queue).toHaveLength(0);
    expect(flush({ sendBeacon })).toBe(false);
  });

  it('falls back to a keepalive fetch when the beacon is refused', () => {
    report({ name: 'FCP', value: 900 }, win(true));
    const doFetch = vi.fn(async () => ({}));
    flush({ sendBeacon: () => false }, doFetch);
    expect(doFetch.mock.calls[0][1]).toMatchObject({ method: 'POST', keepalive: true });
    expect(JSON.parse(doFetch.mock.calls[0][1].body).items[0].name).toBe('FCP');
  });
});

describe('today-ready', () => {
  const perf = (path) => {
    const marks = [];
    return {
      getEntriesByType: () => [{ name: `https://app.test${path}`, type: 'navigate' }],
      getEntriesByName: (name) => marks.filter((m) => m.name === name),
      mark: vi.fn((name) => marks.push({ name, startTime: 812 })),
    };
  };

  it('is marked by Today and reported once, by the vitals client', () => {
    const w = { ...win(false, '/today'), performance: perf('/today') };
    markTodayReady(w);
    markTodayReady(w);
    expect(w.performance.mark).toHaveBeenCalledTimes(1);
    reportTodayReady(w);
    reportTodayReady(w);
    expect(_queue).toHaveLength(1);
    expect(_queue[0]).toMatchObject({ name: 'today-ready', value: 812, route: '/today' });
  });

  it('is not marked after navigating to Today from elsewhere', () => {
    const w = { ...win(false, '/today'), performance: perf('/dining') };
    markTodayReady(w);
    reportTodayReady(w);
    expect(w.performance.mark).not.toHaveBeenCalled();
    expect(_queue).toHaveLength(0);
  });
});
