/**
 * Characterization tests for the filter stack.
 *
 * Nine filters compose here and several disagree with each other in ways that
 * look like bugs and are load-bearing. Each one is recorded with why, so the
 * rewrite is provably faithful first and any change to them is a separate,
 * deliberate commit — the same rule the Python characterization suite follows.
 */

import { describe, it, expect } from 'vitest';
import { filterEvents, activeFilterSummary } from './lib.js';

const ev = (over = {}) => ({
  title: 't', source: 'Luma', category: 'Music', price: '$20',
  zip_code: '11222', address: '123 Franklin St, Brooklyn, NY 11222',
  neighborhood_keys: ['greenpoint'], time_of_day: 'Evening',
  indoor_outdoor: 'indoor', ...over,
});

describe('no filters', () => {
  it('returns everything, and the same array identity is not required', () => {
    const events = [ev(), ev({ title: 'b' })];
    expect(filterEvents(events, {})).toHaveLength(2);
    expect(filterEvents(events)).toHaveLength(2);
  });

  it("treats 'all' in the category set as no category filter", () => {
    const events = [ev({ category: 'Music' }), ev({ category: 'Food' })];
    expect(filterEvents(events, { categories: new Set(['all']) })).toHaveLength(2);
  });
});

describe('location', () => {
  it('matches a zip exactly or anywhere in the address', () => {
    // The address check is a substring match. It is how events whose zip field
    // the server could not populate still get placed.
    const events = [
      ev({ zip_code: '11222', address: 'no zip here' }),
      ev({ zip_code: '', address: '456 Grand St, Brooklyn, NY 11211' }),
      ev({ zip_code: '10001', address: 'Manhattan' }),
    ];
    expect(filterEvents(events, { zips: new Set(['11222']) })).toHaveLength(1);
    expect(filterEvents(events, { zips: new Set(['11211']) })).toHaveLength(1);
    expect(filterEvents(events, { zips: new Set(['11222', '11211']) })).toHaveLength(2);
  });

  it('an explicit zip selection overrides the neighborhood selection', () => {
    // Not intersected — zips win outright. Picking a zip is the narrower,
    // more deliberate act, so it is treated as the whole answer.
    const events = [ev({ neighborhood_keys: ['bushwick'], zip_code: '11222' })];
    const out = filterEvents(events, {
      zips: new Set(['11222']),
      neighborhoods: new Set(['greenpoint']),
    });
    expect(out).toHaveLength(1);
  });

  it('matches a neighborhood by key', () => {
    const events = [ev({ neighborhood_keys: ['greenpoint'] }), ev({ neighborhood_keys: ['bushwick'] })];
    expect(filterEvents(events, { neighborhoods: new Set(['greenpoint']) })).toHaveLength(1);
  });

  it('falls back to zips for events the server labeled loosely', () => {
    const events = [ev({ neighborhood_keys: [], zip_code: '11222' })];
    const out = filterEvents(events, {
      neighborhoods: new Set(['greenpoint']),
      zipsForSelection: ['11222'],
    });
    expect(out).toHaveLength(1);
  });

  it('drops events it cannot place once a location filter is on', () => {
    // "in Williamsburg" has to mean it. An unplaceable event — park programming
    // with no address, a "TBA" venue — is excluded rather than shown anyway.
    const events = [ev({ neighborhood_keys: [], zip_code: '', address: 'TBA' })];
    expect(filterEvents(events, { neighborhoods: new Set(['greenpoint']) })).toHaveLength(0);
    expect(filterEvents(events, {})).toHaveLength(1);
  });
});

describe('indoor and outdoor are deliberately asymmetric', () => {
  const events = [
    ev({ title: 'in', indoor_outdoor: 'indoor' }),
    ev({ title: 'out', indoor_outdoor: 'outdoor' }),
    ev({ title: 'both', indoor_outdoor: 'both' }),
    ev({ title: 'unknown', indoor_outdoor: '' }),
  ];

  it('outdoors only keeps outdoor and both', () => {
    expect(filterEvents(events, { outdoorOnly: true }).map((e) => e.title))
      .toEqual(['out', 'both']);
  });

  it('indoors only also keeps events with no answer at all', () => {
    // The asymmetry, on purpose: most sources publish nothing here, so treating
    // unknown as outdoor would make the outdoors filter return almost
    // everything, while treating it as indoor makes the indoors filter useful.
    expect(filterEvents(events, { indoorOnly: true }).map((e) => e.title))
      .toEqual(['in', 'both', 'unknown']);
  });

  it('is case-insensitive, because sources disagree on capitalization', () => {
    const mixed = [ev({ indoor_outdoor: 'Outdoor' }), ev({ indoor_outdoor: 'BOTH' })];
    expect(filterEvents(mixed, { outdoorOnly: true })).toHaveLength(2);
  });
});

describe('price', () => {
  it('trusts an explicit is_free boolean over the price string', () => {
    const events = [ev({ is_free: true, price: '$40' }), ev({ is_free: false, price: 'Free' })];
    expect(filterEvents(events, { freeOnly: true })).toHaveLength(1);
    expect(filterEvents(events, { freeOnly: true })[0].price).toBe('$40');
  });

  it('reads free, $0 and an empty price as free', () => {
    for (const price of ['Free', 'free', '$0', '']) {
      expect(filterEvents([ev({ price })], { freeOnly: true })).toHaveLength(1);
    }
  });

  it('an unknown price counts as BOTH free and paid', () => {
    // Recorded, not endorsed. `freeOnly` lists "unknown" as free; `paidOnly`
    // only excludes "free", "$0" and "", so "unknown" survives that too. The
    // effect is that an unpriced event shows up under either filter, which errs
    // toward showing rather than hiding — the right direction for a listing.
    const unknown = [ev({ price: 'unknown' })];
    expect(filterEvents(unknown, { freeOnly: true })).toHaveLength(1);
    expect(filterEvents(unknown, { paidOnly: true })).toHaveLength(1);
  });

  it('an empty price is free but not paid', () => {
    const blank = [ev({ price: '' })];
    expect(filterEvents(blank, { freeOnly: true })).toHaveLength(1);
    expect(filterEvents(blank, { paidOnly: true })).toHaveLength(0);
  });

  it('free and paid together return nothing but "unknown"', () => {
    const events = [ev({ price: 'Free' }), ev({ price: '$20' }), ev({ price: 'unknown' })];
    expect(filterEvents(events, { freeOnly: true, paidOnly: true }).map((e) => e.price))
      .toEqual(['unknown']);
  });
});

describe('composition', () => {
  it('filters compose as an AND', () => {
    const events = [
      ev({ title: 'keep', category: 'Music', time_of_day: 'Evening', price: 'Free' }),
      ev({ title: 'wrong cat', category: 'Food', time_of_day: 'Evening', price: 'Free' }),
      ev({ title: 'wrong time', category: 'Music', time_of_day: 'Morning', price: 'Free' }),
      ev({ title: 'wrong price', category: 'Music', time_of_day: 'Evening', price: '$20' }),
    ];
    const out = filterEvents(events, {
      categories: new Set(['Music']),
      times: new Set(['Evening']),
      freeOnly: true,
    });
    expect(out.map((e) => e.title)).toEqual(['keep']);
  });

  it('hides muted sources and labels a missing source Unknown', () => {
    const events = [ev({ source: 'Luma' }), ev({ source: undefined })];
    expect(filterEvents(events, { disabledSources: new Set(['Unknown']) })).toHaveLength(1);
  });

  it('never mutates the input array', () => {
    const events = [ev({ category: 'Music' }), ev({ category: 'Food' })];
    filterEvents(events, { categories: new Set(['Music']) });
    expect(events).toHaveLength(2);
  });
});

describe('activeFilterSummary', () => {
  it('names nothing when nothing is on', () => {
    expect(activeFilterSummary({})).toEqual([]);
    expect(activeFilterSummary({ categories: new Set(['all']) })).toEqual([]);
  });

  it('names each active filter with a key that can clear it', () => {
    const active = activeFilterSummary({
      categories: new Set(['Music']),
      neighborhoods: new Set(['greenpoint']),
      zips: new Set(['11222', '11211']),
      freeOnly: true,
      disabledSources: new Set(['Luma']),
    }, { greenpoint: 'Greenpoint' });

    expect(active.map((a) => a.key)).toEqual(['cats', 'nbhds', 'zips', 'free', 'sources']);
    expect(active.find((a) => a.key === 'nbhds').label).toBe('Greenpoint');
    expect(active.find((a) => a.key === 'zips').label).toBe('2 zip codes');
    expect(active.find((a) => a.key === 'sources').label).toBe('1 source hidden');
  });

  it('gets the singular right', () => {
    const one = activeFilterSummary({ zips: new Set(['11222']) });
    expect(one[0].label).toBe('1 zip code');
  });
});

describe('text search', () => {
  const events = [
    ev({ title: 'Jazz at Barbes', venue: 'Barbes', description: 'A weekly set.' }),
    ev({ title: 'Pottery class', venue: 'Gowanus Studio', description: 'Throw a bowl.' }),
    ev({ title: 'Open mic', venue: 'Pete\'s Candy Store', description: 'Jazz standards welcome.' }),
    ev({ title: 'Market day', venue: 'Grand Army Plaza', category: 'Market' }),
  ];

  it('matches the title', () => {
    expect(filterEvents(events, { query: 'pottery' }).map((e) => e.title))
      .toEqual(['Pottery class']);
  });

  it('matches the venue, because that is often what you remember', () => {
    expect(filterEvents(events, { query: 'gowanus' }).map((e) => e.title))
      .toEqual(['Pottery class']);
  });

  it('matches the description, where the only mention of a thing often is', () => {
    // "Open mic" says nothing about jazz in its title; its description does.
    expect(filterEvents(events, { query: 'jazz' }).map((e) => e.title))
      .toEqual(['Jazz at Barbes', 'Open mic']);
  });

  it('matches the category', () => {
    expect(filterEvents(events, { query: 'market' }).map((e) => e.title))
      .toEqual(['Market day']);
  });

  it('ignores case and surrounding space', () => {
    expect(filterEvents(events, { query: '  JAZZ  ' })).toHaveLength(2);
  });

  it('an empty query filters nothing', () => {
    expect(filterEvents(events, { query: '   ' })).toHaveLength(4);
  });

  it('composes with the other filters rather than replacing them', () => {
    expect(filterEvents(events, {
      query: 'jazz', categories: new Set(['Music']),
    }).map((e) => e.title)).toEqual(['Jazz at Barbes', 'Open mic']);
  });
});

describe('naming the filter responsible for an empty page', () => {
  it('names the search, first', () => {
    // Without this, "116 found, none match your search" rendered as "No events
    // found for this date" — the broken-scraper reading the summary exists to
    // prevent, reintroduced by adding a filter it did not know about.
    const active = activeFilterSummary({ query: 'jazz', categories: new Set(['Music']) });
    expect(active[0]).toEqual({ key: 'query', label: 'Search: "jazz"' });
  });

  it('ignores a query that is only whitespace', () => {
    expect(activeFilterSummary({ query: '   ' })).toEqual([]);
  });

  it('says nothing about a search when there is none', () => {
    const keys = activeFilterSummary({ freeOnly: true }).map((a) => a.key);
    expect(keys).not.toContain('query');
  });
});
