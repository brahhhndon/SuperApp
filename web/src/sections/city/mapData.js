/**
 * What the map draws, kept apart from the map library so it is tested in jsdom.
 *
 * One pin per place, not per event: a venue with three shows tonight is one
 * pin saying 3, and tapping it opens the three. The library clusters the
 * pins themselves (MapLibre's GeoJSON `cluster`), so a borough of pins reads
 * as a few numbered discs until you zoom in.
 */

const MI_PER_KM = 0.621371;
// Brooklyn's middle, where the map opens with nothing to fit.
export const NYC_CENTER = [-73.95, 40.68];

const num = (v) => (typeof v === 'number' && Number.isFinite(v) ? v : null);

/** An event's point as [lon, lat], or null. */
export function pointOf(event) {
  const lat = num(event?.lat);
  const lon = num(event?.lon);
  return lat === null || lon === null ? null : [lon, lat];
}

/** The place key events share a pin by: the point, to about a meter. */
export const placeId = ([lon, lat]) => `${lon.toFixed(5)},${lat.toFixed(5)}`;

/** An event's place key, or null when it has no coordinates. */
export function placeIdOf(event) {
  const point = pointOf(event);
  return point ? placeId(point) : null;
}

/**
 * The pins for `events`: { features (GeoJSON), places: Map(id → events),
 * placed, unplaced }. A feature's properties carry its place id, how many
 * events it holds and the first one's category (the pin's mark).
 */
export function pinsFor(events) {
  const places = new Map();
  let unplaced = 0;
  for (const event of events || []) {
    const point = pointOf(event);
    if (!point) { unplaced += 1; continue; }
    const id = placeId(point);
    if (!places.has(id)) places.set(id, { point, events: [] });
    places.get(id).events.push(event);
  }
  const features = [...places.entries()].map(([id, place]) => ({
    type: 'Feature',
    geometry: { type: 'Point', coordinates: place.point },
    properties: {
      id,
      count: place.events.length,
      label: place.events.length > 1 ? String(place.events.length) : '',
      category: place.events[0].category || 'Other',
      approximate: place.events.every((e) => e.geo === 'osm') ? 1 : 0,
    },
  }));
  return {
    collection: { type: 'FeatureCollection', features },
    places: new Map([...places.entries()].map(([id, p]) => [id, p.events])),
    placed: (events || []).length - unplaced,
    unplaced,
  };
}

/** [[west, south], [east, north]] around the points, or null for none. */
export function boundsOf(points) {
  const list = (points || []).filter(Boolean);
  if (!list.length) return null;
  let [west, south] = list[0];
  let [east, north] = list[0];
  for (const [lon, lat] of list) {
    west = Math.min(west, lon); east = Math.max(east, lon);
    south = Math.min(south, lat); north = Math.max(north, lat);
  }
  return [[west, south], [east, north]];
}

/** Great-circle distance in miles between two [lon, lat] points. */
export function milesBetween(a, b) {
  const rad = (d) => (d * Math.PI) / 180;
  const dLat = rad(b[1] - a[1]);
  const dLon = rad(b[0] - a[0]);
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(rad(a[1])) * Math.cos(rad(b[1])) * Math.sin(dLon / 2) ** 2;
  return 2 * 6371 * Math.asin(Math.min(1, Math.sqrt(h))) * MI_PER_KM;
}

/** "0.3 mi away", "2 mi away", or '' without both points. */
export function distanceWords(from, to) {
  if (!from || !to) return '';
  const mi = milesBetween(from, to);
  if (mi < 0.1) return 'Under 0.1 mi away';
  return `${mi < 10 ? mi.toFixed(1).replace(/\.0$/, '') : Math.round(mi)} mi away`;
}

/** How many of `events` are within `miles` of `me`. */
export function countNear(events, me, miles = 1) {
  if (!me) return 0;
  return (events || []).filter((e) => {
    const p = pointOf(e);
    return p && milesBetween(me, p) <= miles;
  }).length;
}

/**
 * The venues still without a point, once each, for the server to place:
 * [{ venue, address }]. Capped, like the server.
 */
export function venuesToLocate(events, limit = 400) {
  const seen = new Set();
  const out = [];
  for (const e of events || []) {
    if (pointOf(e) || e.geo === 'none') continue;
    const venue = String(e.venue || '').trim();
    const address = String(e.address || '').trim();
    if (!venue && !address) continue;
    const key = `${venue.toLowerCase()}|${address.toLowerCase()}`;
    if (seen.has(key)) continue;
    seen.add(key);
    out.push({ venue, address });
    if (out.length >= limit) break;
  }
  return out;
}

/** The same events with any newly found pins laid on (`found`: "venue|address" → pin). */
export function withPins(events, found) {
  if (!found || !found.size) return events;
  return events.map((e) => {
    if (pointOf(e)) return e;
    const pin = found.get(`${String(e.venue || '').trim().toLowerCase()}|${String(e.address || '').trim().toLowerCase()}`);
    return pin ? { ...e, lat: pin.lat, lon: pin.lon, geo: pin.origin } : e;
  });
}
