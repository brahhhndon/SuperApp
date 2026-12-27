import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { AWAY_MS, watchOpens } from './opens.js';

let visibility;
let sent;
let watch;

beforeEach(() => {
  vi.useFakeTimers();
  visibility = 'visible';
  sent = [];
  vi.spyOn(document, 'visibilityState', 'get').mockImplementation(() => visibility);
  vi.stubGlobal('Blob', class { constructor(parts) { this.text = parts.join(''); } });
  navigator.sendBeacon = (url, blob) => { sent.push([url, JSON.parse(blob.text).items.map((i) => [i.name, i.route])]); return true; };
  watch = watchOpens();
});
afterEach(() => { watch.stop(); delete navigator.sendBeacon; vi.unstubAllGlobals(); vi.restoreAllMocks(); vi.useRealTimers(); });

const go = (to) => { visibility = to; document.dispatchEvent(new Event('visibilitychange')); };

describe('sections opened', () => {
  it('counts arriving in a section, not moving inside it, and says only which', () => {
    ['/', '/today', '/money', '/money/activity', '/money/activity/t1', '/today'].forEach(watch.arrive);
    expect(sent).toEqual([]);
    go('hidden');
    expect(sent).toEqual([['/api/vitals', [['open', '/today'], ['open', '/money'], ['open', '/today']]]]);
  });

  it('coming back counts again only after a while away', () => {
    watch.arrive('/today');
    go('hidden');
    vi.advanceTimersByTime(AWAY_MS - 1);
    go('visible');
    go('hidden');
    expect(sent).toHaveLength(1);
    vi.advanceTimersByTime(AWAY_MS);
    go('visible');
    go('hidden');
    expect(sent).toHaveLength(2);
  });
});
