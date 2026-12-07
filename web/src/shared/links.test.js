/**
 * The link builder (ARCHITECTURE.md §6): one test per app, against the
 * formats each vendor documents.
 */
import { describe, expect, it } from 'vitest';
import {
  appleDirections, citymapperDirections, destinationText, googleDirections, googleRoute, linkProps, opensApp,
  uberRide, WAYPOINT_LIMIT,
} from './links.js';

const CITY = 'Ciudad de México';
const PUJOL = { name: 'Pujol', area: 'Polanco', lat: 19.4326, lon: -99.1962, google_place_id: 'ChIJpujol' };
const IPHONE = { userAgent: 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_4 like Mac OS X)', platform: 'iPhone', maxTouchPoints: 5 };

const query = (url) => Object.fromEntries(new URL(url).searchParams);

describe('the destination in words', () => {
  it('prefers the address, then the name with its area, then the pin', () => {
    expect(destinationText({ ...PUJOL, address: 'Tennyson 133' }, CITY)).toBe('Tennyson 133, Ciudad de México');
    expect(destinationText(PUJOL, CITY)).toBe('Pujol, Polanco, Ciudad de México');
    expect(destinationText({ lat: 1, lon: 2 }, CITY)).toBe('1,2');
    expect(destinationText({}, CITY)).toBeNull();
  });
});

describe('Google Maps', () => {
  it('lands on the business by its place id', () => {
    const url = googleDirections(PUJOL, { mode: 'transit', city: CITY });
    expect(url.startsWith('https://www.google.com/maps/dir/?')).toBe(true);
    expect(query(url)).toEqual({
      api: '1', travelmode: 'transit', destination: 'Pujol, Ciudad de México', destination_place_id: 'ChIJpujol',
    });
  });

  it('opens the app by its scheme, named, since the scheme takes no place ids', () => {
    expect(googleDirections(PUJOL, { city: CITY, app: true }))
      .toBe('comgooglemaps://?daddr=Pujol%2C%20Polanco%2C%20Ciudad%20de%20M%C3%A9xico&directionsmode=walking');
  });

  it('routes through at most nine waypoints, with place ids only when every stop has one', () => {
    const stops = Array.from({ length: 12 }, (_, i) => ({ name: `Stop ${i}`, google_place_id: `p${i}` }));
    const all = query(googleRoute(stops, { city: CITY }));
    expect(all.waypoints.split('|')).toHaveLength(WAYPOINT_LIMIT);
    expect(all.waypoint_place_ids.split('|')).toHaveLength(WAYPOINT_LIMIT);
    const some = query(googleRoute([{ name: 'A' }, { name: 'B', google_place_id: 'b' }], { city: CITY }));
    expect(some.waypoint_place_ids).toBeUndefined();
    expect(some.destination_place_id).toBe('b');
    expect(googleRoute([], {})).toBeNull();
  });
});

describe('Apple Maps', () => {
  it('uses the unified directions URL with Apple’s mode names', () => {
    const url = appleDirections(PUJOL, { mode: 'bicycling', city: CITY });
    expect(url.startsWith('https://maps.apple.com/directions?')).toBe(true);
    expect(query(url)).toEqual({ destination: 'Pujol, Polanco, Ciudad de México', mode: 'cycling' });
    expect(query(appleDirections(PUJOL, { mode: 'transit' })).mode).toBe('transit');
  });

  it('uses a pin only when it is exact and there is nothing to name', () => {
    expect(query(appleDirections({ lat: 19.4, lon: -99.1 })).destination).toBe('19.4,-99.1');
    expect(appleDirections({ lat: 19.4, lon: -99.1, approximate: true })).toBeNull();
  });
});

describe('Citymapper', () => {
  it('sends the exact pin, the name and the address', () => {
    const url = citymapperDirections({ ...PUJOL, address: 'Tennyson 133' });
    expect(url.startsWith('https://citymapper.com/directions?')).toBe(true);
    expect(query(url)).toEqual({ endcoord: '19.4326,-99.1962', endname: 'Pujol', endaddress: 'Tennyson 133' });
  });

  it('offers nothing for a rounded pin or none', () => {
    expect(citymapperDirections({ ...PUJOL, approximate: true })).toBeNull();
    expect(citymapperDirections({ name: 'Pujol' })).toBeNull();
  });
});

describe('Uber', () => {
  it('drops off at the pin', () => {
    const url = uberRide(PUJOL);
    expect(url.startsWith('https://m.uber.com/looking?')).toBe(true);
    expect(JSON.parse(new URL(url).searchParams.get('drop[0]'))).toEqual({ latitude: 19.4326, longitude: -99.1962 });
    expect(uberRide({ name: 'Pujol' })).toBeNull();
  });
});

describe('opening the app on an iPhone', () => {
  it('lets Apple Maps and Citymapper take their links in the same tab', () => {
    for (const url of [appleDirections(PUJOL), citymapperDirections(PUJOL)]) {
      expect(opensApp(url)).toBe(true);
      expect(linkProps(url, IPHONE)).toEqual({});
    }
    expect(linkProps('https://example.com', IPHONE)).toEqual({ target: '_blank', rel: 'noreferrer' });
  });
});
