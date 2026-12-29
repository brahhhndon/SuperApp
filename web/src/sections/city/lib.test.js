/**
 * Characterization tests for the logic lifted out of city's original
 * hand-written page. That page has since been deleted along with the per-app
 * deployments, which is exactly why these tests matter: they say what the
 * behavior is, rather than only that two implementations agree.
 *
 * The original had no tests at all — 2,733 lines of hand-written HTML — so these
 * record what it *does*, not what it should do, exactly as the Python
 * characterization suite does for the scrapers. Where the behavior looks odd
 * the test says so and keeps it; changing it is a later, deliberate commit.
 */

import { describe, it, expect } from 'vitest';
import {
  eventStatus, EVENT_STATUS_WORDS,
  startMinutes, cmpWhen, applySort, formatCardDate, todayIso, addDays,
  weekendStart,
  visibleEvents, sourceCounts, inBorough,
} from './lib.js';

const at = (time, extra = {}) => ({ title: 'x', time, _event_date: '2026-09-12', ...extra });

describe('startMinutes', () => {
  it('reads a 12-hour clock', () => {
    expect(startMinutes(at('7:30 PM'))).toBe(19 * 60 + 30);
    expect(startMinutes(at('7:30 AM'))).toBe(7 * 60 + 30);
    expect(startMinutes(at('8 PM'))).toBe(20 * 60);
  });

  it('puts noon and midnight on the right side of the clock', () => {
    // The `% 12` is why: 12 PM must be 720, not 1440, and 12 AM must be 0.
    expect(startMinutes(at('12:00 PM'))).toBe(12 * 60);
    expect(startMinutes(at('12:00 AM'))).toBe(0);
    expect(startMinutes(at('7-9pm'))).toBe(19 * 60);
    expect(startMinutes(at('7:30–10:00pm'))).toBe(19 * 60 + 30);
    expect(startMinutes(at('11-1pm'))).toBe(11 * 60);
    expect(startMinutes(at('8:00pm – 11:00pm'))).toBe(20 * 60);
  });

  it('does not take the day of a date for the start of a span', () => {
    for (const time of ['Dec 12 - 8pm', 'December 12 – 8:00 PM', 'Fri, Dec. 12 to 8pm', 'Sept 7 - 8pm', '12/12 - 8pm', '2026-12-12 - 8pm', 'Dec 12 - 8-10pm']) {
      expect(startMinutes(at(time)), time).toBe(20 * 60);
    }
    expect(startMinutes(at('Dec 12, 7-9pm'))).toBe(19 * 60);
    for (const time of ['8 - 10pm', '8-10pm', '2026-12-12 8-10pm']) expect(startMinutes(at(time)), time).toBe(20 * 60);
  });

  it('sorts anything it cannot read past the end of the day', () => {
    // 1441, not 0. An all-day event at 00:00 would head the list every time.
    for (const time of ['', 'All day', 'TBA', undefined]) {
      expect(startMinutes(at(time))).toBe(24 * 60 + 1);
    }
  });

  it('finds a time embedded in a longer string', () => {
    expect(startMinutes(at('Doors 8:00 PM · 21+'))).toBe(20 * 60);
  });
});

describe('cmpWhen', () => {
  const dated = (d, time) => ({ _event_date: d, time, title: d + time });

  it('orders by date, then by time within a date', () => {
    const list = [
      dated('2026-09-13', '9:00 AM'),
      dated('2026-09-12', '8:00 PM'),
      dated('2026-09-12', '9:00 AM'),
    ];
    expect(list.slice().sort(cmpWhen).map((e) => e.title)).toEqual([
      '2026-09-129:00 AM', '2026-09-128:00 PM', '2026-09-139:00 AM',
    ]);
  });

  it('puts undated events last, whatever time they claim', () => {
    // The bug this fixed: '' sorts before every real date, so a 6 PM reddit
    // discussion post outranked the 7:30 AM events. Reddit posts are the only
    // undated source and there are always a few.
    const list = [
      { _event_date: '', time: '6:00 PM', title: 'reddit thread' },
      { _event_date: '2026-09-12', time: '7:30 AM', title: 'early gig' },
    ];
    expect(list.slice().sort(cmpWhen).map((e) => e.title)).toEqual(['early gig', 'reddit thread']);
  });

  it('falls back to time when neither has a date', () => {
    const list = [
      { _event_date: '', time: '9:00 PM', title: 'late' },
      { _event_date: '', time: '9:00 AM', title: 'early' },
    ];
    expect(list.slice().sort(cmpWhen).map((e) => e.title)).toEqual(['early', 'late']);
  });
});

describe('applySort', () => {
  const list = [
    { title: 'a', _event_date: '2026-09-13', time: '8:00 PM', popularity: 0.1 },
    { title: 'b', _event_date: '2026-09-12', time: '8:00 PM', popularity: 0.9 },
    { title: 'c', _event_date: '2026-09-12', time: '9:00 AM' },
  ];

  it("'best' returns the server's own ranking untouched", () => {
    // Not a copy — the same array. The server ranks across all ten sources with
    // information the browser does not have, so re-sorting would discard it.
    expect(applySort(list, 'best')).toBe(list);
  });

  it("'time' is chronological", () => {
    expect(applySort(list, 'time').map((e) => e.title)).toEqual(['c', 'b', 'a']);
  });

  it("'popular' ranks by popularity and breaks ties chronologically", () => {
    expect(applySort(list, 'popular').map((e) => e.title)).toEqual(['b', 'c', 'a']);
  });

  it('treats a missing popularity as the middle of the range, not zero', () => {
    // `?? 0.5`, so an event no source published attendance for sits between the
    // popular and the unpopular rather than at the bottom. Seven of ten sources
    // publish nothing, so scoring them 0 would bury most of the results.
    const sorted = applySort(list, 'popular');
    expect(sorted.map((e) => e.title)).toEqual(['b', 'c', 'a']);
  });

  it('never mutates its input', () => {
    const before = list.map((e) => e.title);
    applySort(list, 'time');
    applySort(list, 'popular');
    expect(list.map((e) => e.title)).toEqual(before);
  });
});

describe('dates', () => {
  it('formats a card date without slipping a day', () => {
    // Built from parts, not `new Date("2026-09-12")` — the string form parses as
    // UTC and renders local, so every date west of Greenwich shows the day before.
    expect(formatCardDate('2026-09-12')).toMatch(/Sep 12/);
    expect(formatCardDate('2026-01-01')).toMatch(/Jan 1\b/);
  });

  it('passes through anything that is not an ISO date', () => {
    expect(formatCardDate('')).toBe('');
    expect(formatCardDate('next Friday')).toBe('next Friday');
  });

  it('reads today in local time', () => {
    expect(todayIso(new Date(2026, 8, 12))).toBe('2026-09-12');
    // 11 PM on the 12th is still the 12th, which toISOString would call the 13th.
    expect(todayIso(new Date(2026, 8, 12, 23, 30))).toBe('2026-09-12');
  });

  it('adds days across a month boundary', () => {
    expect(addDays('2026-09-30', 1)).toBe('2026-10-01');
    expect(addDays('2026-01-01', -1)).toBe('2025-12-31');
  });

  it('finds the Friday of the coming weekend', () => {
    expect(weekendStart('2026-09-09')).toBe('2026-09-11');   // Wed -> Fri
    expect(weekendStart('2026-09-11')).toBe('2026-09-11');   // Fri -> itself
  });

  it('leaves you where you are if it is already the weekend', () => {
    // Clicking "This Weekend" on a Saturday should not jump forward six days.
    expect(weekendStart('2026-09-12')).toBe('2026-09-12');   // Sat
    expect(weekendStart('2026-09-13')).toBe('2026-09-13');   // Sun
  });
});

/* `describe('calendar export')` was here — thirteen tests over `buildIcs`,
   `icsEscape`, `icsStamp`, `icsFilename` and `hashString`.

   The server builds the file now, so the behavior these pinned moved with it:
   escaping order and the octet fold are `apps/dining/tests/test_ics_export.py`
   (33 tests against RFC 5545), and this app's own decisions — the two-hour
   default end, the clamp that stops a late start spilling into the next day,
   the all-day fallback, the stable UID — are `apps/city/tests/
   test_event_ics.py`. Nothing is less covered; it is covered where the code
   is. */

describe('filtering', () => {
  const events = [
    { title: 'a', source: 'Luma', _event_date: '2026-09-12', time: '9:00 PM' },
    { title: 'b', source: 'Dice.fm', _event_date: '2026-09-12', time: '8:00 PM' },
    { title: 'c', source: 'Luma', _event_date: '2026-09-12', time: '7:00 PM' },
  ];

  it('hides the sources whose chips are off', () => {
    const out = visibleEvents(events, { disabledSources: new Set(['Luma']) });
    expect(out.map((e) => e.title)).toEqual(['b']);
  });

  it('filters before sorting', () => {
    const out = visibleEvents(events, { disabledSources: new Set(['Dice.fm']), sort: 'time' });
    expect(out.map((e) => e.title)).toEqual(['c', 'a']);
  });

  it('counts sources, most first', () => {
    expect(sourceCounts(events)).toEqual([
      { source: 'Luma', count: 2 },
      { source: 'Dice.fm', count: 1 },
    ]);
  });

  it('breaks a count tie alphabetically so the chips do not reshuffle', () => {
    const tied = [{ source: 'Zeta' }, { source: 'Alpha' }];
    expect(sourceCounts(tied).map((s) => s.source)).toEqual(['Alpha', 'Zeta']);
  });

  it('labels an event with no source rather than dropping it', () => {
    expect(sourceCounts([{ title: 'x' }])).toEqual([{ source: 'Unknown', count: 1 }]);
  });
});

describe('eventStatus', () => {
  // Sold out, cancelled and moved were all "sold out" until 2026-11-06.
  it('reads the server\'s own status first', () => {
    expect(eventStatus({ event_status: 'cancelled', tickets_sold_out: true })).toBe('cancelled');
    expect(eventStatus({ event_status: 'moved' })).toBe('moved');
    expect(eventStatus({ event_status: 'sold_out' })).toBe('sold_out');
  });

  it('falls back to the ticket flag a cached result carries, and to nothing', () => {
    expect(eventStatus({ tickets_sold_out: true })).toBe('sold_out');
    expect(eventStatus({ tickets_sold_out: null })).toBeNull();
    expect(eventStatus({ event_status: 'toString' })).toBeNull();
    expect(eventStatus(undefined)).toBeNull();
  });

  it('has a word for every status', () => {
    expect(Object.values(EVENT_STATUS_WORDS)).toEqual(['Sold out', 'Cancelled', 'Moved']);
  });
});


describe('followableArtists', () => {
  it('offers the headline, a bill\'s acts and the line-up, never a tour name', async () => {
    const { followableArtists } = await import('./lib.js');
    expect(followableArtists({ title: 'Caribou: Honey Tour' })).toEqual(['Caribou']);
    expect(followableArtists({ title: 'Four Tet b2b Floating Points' })).toEqual(['Four Tet', 'Floating Points']);
    expect(followableArtists({ title: 'Bonobo (DJ Set)', lineup: ['Jayda G', 'and 3 more listings'] }))
      .toEqual(['Bonobo', 'Jayda G']);
    expect(followableArtists({})).toEqual([]);
  });

  it('keys a name the way the server does', async () => {
    const { followKey } = await import('./lib.js');
    expect(followKey('The National')).toBe('national');
    expect(followKey('Beyoncé & Friends')).toBe('beyonce and friends');
    expect(followKey('Fred again.. feat. Skrillex')).toBe('fred again');
  });
});

describe('inBorough', () => {
  const evs = [
    { title: 'a', borough: 'Brooklyn' },
    { title: 'b', borough: 'Manhattan' },
    { title: 'c', borough: '' },
    { title: 'd' },
  ];
  it('keeps the picked borough and the events no borough could be found for', () => {
    expect(inBorough(evs, 'Manhattan').map((e) => e.title)).toEqual(['b', 'c', 'd']);
  });
  it('drops nothing when no borough is picked', () => {
    expect(inBorough(evs, '')).toBe(evs);
  });
});
