import { describe, expect, it } from 'vitest';
import {
  boundsOf, countNear, distanceWords, milesBetween, pinsFor, pointOf, venuesToLocate, withPins,
} from './mapData.js';

const ev = (title, over = {}) => ({ title, venue: 'Elsewhere', address: '599 Johnson Ave', category: 'Music', ...over });

describe('pins', () => {
  it('is one pin per place, with its events and a count', () => {
    const events = [
      ev('A', { lat: 40.7066, lon: -73.9232 }),
      ev('B', { lat: 40.7066, lon: -73.9232, category: 'Arts' }),
      ev('C', { lat: 40.67354, lon: -73.99158, venue: 'The Bell House', geo: 'osm' }),
      ev('D'),
    ];
    const pins = pinsFor(events);
    expect(pins.placed).toBe(3);
    expect(pins.unplaced).toBe(1);
    expect(pins.collection.features).toHaveLength(2);
    const [two, one] = pins.collection.features;
    expect(two.properties).toMatchObject({ count: 2, label: '2', category: 'Music', approximate: 0 });
    expect(two.geometry.coordinates).toEqual([-73.9232, 40.7066]);
    expect(one.properties).toMatchObject({ count: 1, label: '', approximate: 1 });
    expect(pins.places.get(two.properties.id).map((e) => e.title)).toEqual(['A', 'B']);
  });

  it('reads only numbers as a point', () => {
    expect(pointOf({ lat: '40.7', lon: -73.9 })).toBeNull();
    expect(pointOf({ lat: Number.NaN, lon: -73.9 })).toBeNull();
    expect(pointOf({ lat: 40.7, lon: -73.9 })).toEqual([-73.9, 40.7]);
  });

  it('frames the points', () => {
    expect(boundsOf([])).toBeNull();
    expect(boundsOf([[-73.9, 40.7], [-74.0, 40.6], [-73.8, 40.75]])).toEqual([[-74.0, 40.6], [-73.8, 40.75]]);
  });
});

describe('distance', () => {
  const home = [-73.9442, 40.6782];
  it('is in miles', () => {
    // Barclays Center to Brooklyn Steel is about 3 miles as the crow flies.
    expect(milesBetween([-73.97528, 40.68266], [-73.9385, 40.7193])).toBeGreaterThan(2.8);
    expect(milesBetween([-73.97528, 40.68266], [-73.9385, 40.7193])).toBeLessThan(3.3);
  });
  it('is said plainly', () => {
    expect(distanceWords(home, home)).toBe('Under 0.1 mi away');
    expect(distanceWords(home, [-73.9442, 40.6927])).toBe('1 mi away');
    expect(distanceWords(null, home)).toBe('');
  });
  it('counts what is near', () => {
    const events = [ev('Near', { lat: 40.6800, lon: -73.9450 }), ev('Far', { lat: 40.75, lon: -73.99 }), ev('None')];
    expect(countNear(events, home, 1)).toBe(1);
    expect(countNear(events, null)).toBe(0);
  });
});

describe('placing the rest', () => {
  it('asks once per venue, and not for a venue already looked for', () => {
    const events = [ev('A'), ev('B', { venue: 'elsewhere', address: '599 johnson ave' }), ev('C', { lat: 40.7, lon: -73.9 }),
      ev('D', { venue: 'Gone', geo: 'none' }), ev('E', { venue: '', address: '' })];
    expect(venuesToLocate(events)).toEqual([{ venue: 'Elsewhere', address: '599 Johnson Ave' }]);
  });

  it('lays found pins on the events without one', () => {
    const found = new Map([['elsewhere|599 johnson ave', { lat: 40.7066, lon: -73.9232, origin: 'osm' }]]);
    const placed = withPins([ev('A'), ev('B', { lat: 40.1, lon: -73.1 })], found);
    expect(placed[0]).toMatchObject({ lat: 40.7066, lon: -73.9232, geo: 'osm' });
    expect(placed[1]).toMatchObject({ lat: 40.1, lon: -73.1 });
  });
});
