/**
 * Faceted counts: what each control shows before it is clicked.
 *
 * The rule under test is the one that makes multi-select read correctly — a
 * facet is counted with its own filter lifted, so "Music 12, Food 8" means
 * "12 if you pick Music, 8 if you pick Food", not "8 Food events that are also
 * Music". Getting that backwards produces a control surface where selecting
 * anything makes every other number go to zero.
 */

import { describe, it, expect } from 'vitest';
import { facetCounts, filterEvents } from './lib.js';

const ev = (over = {}) => ({
  title: 't', source: 'Luma', category: 'Music', price: '$20', is_free: false,
  zip_code: '11222', address: '123 Franklin St, Brooklyn, NY 11222',
  neighborhood_keys: ['greenpoint'], time_of_day: 'Evening',
  indoor_outdoor: 'indoor', ...over,
});

const EVENTS = [
  ev({ category: 'Music', time_of_day: 'Evening', is_free: false }),
  ev({ category: 'Music', time_of_day: 'Evening', is_free: true, price: 'free' }),
  ev({ category: 'Music', time_of_day: 'Morning', is_free: true, price: 'free' }),
  ev({ category: 'Food', time_of_day: 'Evening', is_free: false }),
  ev({ category: 'Food', time_of_day: 'Morning', is_free: false }),
  ev({ category: 'Arts', time_of_day: 'Afternoon', is_free: true, price: 'free',
       indoor_outdoor: 'outdoor', neighborhood_keys: ['williamsburg'] }),
];

describe('with nothing selected', () => {
  it('counts every category across the whole set', () => {
    const f = facetCounts(EVENTS, {});
    expect(f.categories).toEqual({ Music: 3, Food: 2, Arts: 1 });
  });

  it('counts times of day', () => {
    const f = facetCounts(EVENTS, {});
    expect(f.times).toEqual({ Evening: 3, Morning: 2, Afternoon: 1 });
  });

  it('counts free and paid separately', () => {
    const f = facetCounts(EVENTS, {});
    expect(f.free).toBe(3);
    expect(f.paid).toBe(3);
  });
});

describe('a facet does not count against itself', () => {
  it('still offers every other category once one is selected', () => {
    // The bug this guards: counting Food against a filter that already says
    // "category = Music" reports 0, and the whole control surface dies after
    // the first click.
    const f = facetCounts(EVENTS, { categories: new Set(['Music']) });
    expect(f.categories).toEqual({ Music: 3, Food: 2, Arts: 1 });
  });

  it('but other facets do narrow to the selection', () => {
    const f = facetCounts(EVENTS, { categories: new Set(['Music']) });
    // Only the three Music events remain when counting times.
    expect(f.times).toEqual({ Evening: 2, Morning: 1 });
    expect(f.free).toBe(2);
    expect(f.paid).toBe(1);
  });
});

describe('cross-filtering', () => {
  it('narrows category counts by the selected time', () => {
    const f = facetCounts(EVENTS, { times: new Set(['Evening']) });
    expect(f.categories).toEqual({ Music: 2, Food: 1 });
    expect(f.categories.Arts).toBeUndefined();
  });

  it('narrows category counts by free', () => {
    const f = facetCounts(EVENTS, { freeOnly: true });
    expect(f.categories).toEqual({ Music: 2, Arts: 1 });
  });

  it('lifts free and paid together, so both stay offerable', () => {
    // freeOnly and paidOnly are one choice with three states. Counting paid
    // against freeOnly would always be 0 and the control could never be
    // switched back.
    const f = facetCounts(EVENTS, { freeOnly: true });
    expect(f.free).toBe(3);
    expect(f.paid).toBe(3);
  });

  it('lifts indoor and outdoor together for the same reason', () => {
    const f = facetCounts(EVENTS, { outdoorOnly: true });
    expect(f.outdoor).toBe(1);
    expect(f.indoor).toBe(5);
  });
});

describe('neighbourhoods', () => {
  it('counts an event under every neighborhood it belongs to', () => {
    const overlapping = [ev({ neighborhood_keys: ['greenpoint', 'williamsburg'] })];
    const f = facetCounts(overlapping, {});
    expect(f.neighborhoods).toEqual({ greenpoint: 1, williamsburg: 1 });
  });

  it('reports a known neighborhood with no events as zero rather than absent', () => {
    // A chip that vanishes when it hits zero makes the control surface jump
    // around; one that grays out stays where the reader last saw it.
    const f = facetCounts(EVENTS, {}, { neighborhoodKeys: ['greenpoint', 'bushwick'] });
    expect(f.neighborhoods.bushwick).toBe(0);
    expect(f.neighborhoods.greenpoint).toBe(5);
  });

  it('lifts its own selection, including the zips that narrow it', () => {
    const f = facetCounts(EVENTS, {
      neighborhoods: new Set(['williamsburg']),
      zips: new Set(['11249']),
    });
    expect(f.neighborhoods.greenpoint).toBe(5);
  });
});

describe('empty input', () => {
  it('returns zeroed facets rather than throwing', () => {
    const f = facetCounts([], {});
    expect(f.categories).toEqual({});
    expect(f.free).toBe(0);
    expect(f.outdoor).toBe(0);
  });
});

describe('counts agree with the filter they describe', () => {
  // The property that matters: clicking a chip returns exactly the number the
  // chip promised. Restating a predicate instead of running it broke this for
  // "unknown" prices, which filterEvents counts as paid and the restatement
  // counted as neither.
  const AWKWARD = [
    ev({ price: 'unknown', is_free: undefined }),
    ev({ price: '', is_free: undefined }),
    ev({ price: 'Free', is_free: undefined }),
    ev({ price: '$25', is_free: undefined }),
    ev({ indoor_outdoor: '', is_free: undefined, price: '$5' }),
    ev({ indoor_outdoor: 'both', is_free: undefined, price: '$5' }),
  ];

  const pairs = [
    ['free', { freeOnly: true }],
    ['paid', { paidOnly: true }],
    ['outdoor', { outdoorOnly: true }],
    ['indoor', { indoorOnly: true }],
  ];

  for (const [key, filter] of pairs) {
    it(`${key} promises what filtering delivers`, () => {
      const counts = facetCounts(AWKWARD, {});
      expect(counts[key]).toBe(filterEvents(AWKWARD, filter).length);
    });
  }
});

describe('a search narrows what the chips promise', () => {
  it('counts against the query rather than ignoring it', () => {
    // `query` is never lifted the way a facet's own filter is: it has no chips
    // to count, and a search for "yoga" that left Music promising forty while
    // the page showed three would make every number on screen a lie.
    const events = [
      ev({ category: 'Music', title: 'Yoga and beats' }),
      ev({ category: 'Music', title: 'Loud show' }),
      ev({ category: 'Music', title: 'Another show' }),
      ev({ category: 'Sports', title: 'Sunrise yoga' }),
    ];
    expect(facetCounts(events, {}).categories).toEqual({ Music: 3, Sports: 1 });
    expect(facetCounts(events, { query: 'yoga' }).categories)
      .toEqual({ Music: 1, Sports: 1 });
  });
});
