/**
 * Which sources answered, and which came back with nothing.
 *
 * The chips were derived from the events themselves, which can only ever show
 * a source that returned something — so the one case worth seeing was the one
 * case invisible. Reddit was blocked for three days and this screen looked
 * exactly like a quiet Tuesday; it was found by curling the health endpoint,
 * not by using the app.
 */
import { describe, expect, it } from 'vitest';
import { sourceRows } from './lib.js';

const ev = (source) => ({ source, title: 't', _event_date: '2026-09-12' });

const SERVER = {
  counts: { Eventbrite: 3, 'Do NYC': 1, Reddit: 0, Luma: 0 },
  unconfigured: ['Ticketmaster', 'the skint'],
};

describe('sourceRows', () => {
  it('lists a source that returned nothing', () => {
    const rows = sourceRows([ev('Eventbrite'), ev('Eventbrite'), ev('Eventbrite'), ev('Do NYC')], SERVER);
    const reddit = rows.find((r) => r.source === 'Reddit');
    expect(reddit).toEqual({ source: 'Reddit', count: 0, state: 'silent' });
  });

  it('keeps unconfigured apart from silent', () => {
    // A source nobody gave a key to has not failed. Folding the two together is
    // how "not set up" starts reading as "broken".
    const rows = sourceRows([ev('Eventbrite')], SERVER);
    expect(rows.find((r) => r.source === 'Ticketmaster').state).toBe('unconfigured');
    expect(rows.find((r) => r.source === 'Reddit').state).toBe('silent');
  });

  it('counts what actually survived filtering, not what the source returned', () => {
    // The server counts before the date filter and dedupe, deliberately — a
    // source whose rows were later discarded is working. What belongs on a chip
    // is how many you can see.
    const rows = sourceRows([ev('Eventbrite')], SERVER);
    expect(rows.find((r) => r.source === 'Eventbrite').count).toBe(1);
  });

  it('orders answered first, then silent, then unconfigured', () => {
    const rows = sourceRows([ev('Eventbrite'), ev('Do NYC')], SERVER);
    expect(rows.map((r) => r.state)).toEqual([
      'ok', 'ok', 'silent', 'silent', 'unconfigured', 'unconfigured',
    ]);
  });

  it('still renders when the server sent no sources block', () => {
    // An older server, or a cached response from before this shipped.
    const rows = sourceRows([ev('Luma'), ev('Luma'), ev('Reddit')], undefined);
    expect(rows).toEqual([
      { source: 'Luma', count: 2, state: 'ok' },
      { source: 'Reddit', count: 1, state: 'ok' },
    ]);
  });

  it('keeps a source that produced events but is missing from the server list', () => {
    // Better a row we cannot explain than an event whose origin is nowhere.
    const rows = sourceRows([ev('Songkick')], SERVER);
    expect(rows.find((r) => r.source === 'Songkick')).toEqual({
      source: 'Songkick', count: 1, state: 'ok',
    });
  });

  it('says nothing is wrong when every source answered', () => {
    const rows = sourceRows(
      [ev('Eventbrite'), ev('Luma')],
      { counts: { Eventbrite: 1, Luma: 1 }, unconfigured: [] },
    );
    expect(rows.every((r) => r.state === 'ok')).toBe(true);
  });
});
