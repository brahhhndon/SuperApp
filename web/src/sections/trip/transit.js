import { useEffect, useState } from 'react';
import { trip as api } from '../../shared/api.js';
import { distanceM, walkMinutes } from './lib.js';

/**
 * Travel times between stops (apps/trip/transit.py). The server answers Google Routes' transit time
 * where it is configured and the walking estimate always; with no answer (offline, or before it
 * arrives) each leg is the walking estimate worked out here, the one the app has always used.
 */

function pin(stop) {
  const place = (stop?.places || []).find((p) => p?.lat != null && p?.lon != null);
  return place ? { lat: Number(place.lat), lon: Number(place.lon) } : null;
}

/** The walking legs of a day's stops, worked out on the phone. */
export function walkingLegs(stops) {
  const pinned = (stops || []).filter(pin);
  return pinned.slice(1).map((to, i) => {
    const from = pinned[i];
    const a = pin(from);
    const b = pin(to);
    const meters = Math.round(distanceM(a.lat, a.lon, b.lat, b.lon));
    const walk = { minutes: walkMinutes(meters), meters, mode: 'walk', source: 'estimate' };
    return { from: from.id, to: to.id, walk, transit: null, best: walk };
  });
}

function distance(meters) {
  if (meters == null) return '';
  return meters >= 1000 ? `${(meters / 1000).toFixed(1)} km` : `${meters} m`;
}

/** "25 min by transit · 7.4 km" or "12 min walk · 900 m". */
export function legLabel(leg) {
  const best = leg?.best;
  if (!best) return '';
  const what = best.mode === 'transit' ? `${best.minutes} min by transit` : `${best.minutes} min walk`;
  return `${what} · ${distance(best.meters)}`;
}

/** The legs of one day, keyed by the stop each leaves from. */
export function useLegs(day, stops) {
  const [answer, setAnswer] = useState(null);
  useEffect(() => {
    let live = true;
    if (!day || !/^\d{4}-\d{2}-\d{2}$/.test(day)) return undefined;
    api.get('/transit/legs', { params: { date: day } })
      .then((r) => { if (live && Array.isArray(r?.legs)) setAnswer({ day, legs: r.legs }); })
      .catch(() => {});
    return () => { live = false; };
  }, [day]);
  // Another day's answer is not this one's: the walk until this day's arrives.
  const legs = (answer && answer.day === day && answer.legs) || walkingLegs(stops);
  return Object.fromEntries(legs.map((l) => [l.from, l]));
}

/** "Leave by" from where the phone is: the server's faster of a walk and transit, or null. */
export async function leaveFrom(here, stopId) {
  try {
    const r = await api.post('/transit/leave', { lat: here.lat, lon: here.lon, stop_id: stopId });
    return r && r.best ? r : null;
  } catch {
    return null;
  }
}
