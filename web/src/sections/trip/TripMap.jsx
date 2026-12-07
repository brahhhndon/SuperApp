import { useCallback, useContext, useEffect, useRef, useState } from 'react';
import L from 'leaflet';
import 'leaflet/dist/leaflet.css';
import Icon from '../../shared/Icon.jsx';
import { TripConfigContext } from './tripConfig.js';

/**
 * The explorer's places on a map — the same ones its list shows, through the
 * same filters, colored by who recommended them, how highly, or which day the
 * plan takes you there. A pin opens the place's sheet; zoomed in, the places
 * worth reading carry their names; and what is in view is reported back so the
 * explorer can list it beside the map. Bubbles alone, with nothing to read and
 * nothing to tap through to, were the HTML explorer's map, and unusable.
 *
 * Loaded on its own (it is the only screen that needs a map library), and only
 * when the map is asked for, so a phone that never opens it never downloads
 * it. Pins are SVG circles styled from the shared tokens, so they follow the
 * theme; the tiles are OpenStreetMap's, credited as its license asks.
 */

const LABEL_ZOOM = 15;                      // names show from street level in
const TILES = 'https://tile.openstreetmap.org/{z}/{x}/{y}.png';
const RADIUS = { today: 9, all3: 9, two_lead: 8, must: 8, two: 7, lead: 7, planned: 6, worth: 6,
  one: 5, nearby: 5, none: 4, research: 4, other: 4 };
// A finger is not a cursor: on a touch screen every pin is drawn two pixels
// bigger and sits on an invisible disc the size of a fingertip, so a tap near
// it counts. The phone showed pins that only answered when zoomed right in.
const COARSE = Boolean(globalThis.matchMedia?.('(pointer: coarse)')?.matches);
const HIT_RADIUS = 18;

/** Which pins carry a name when zoomed in: the ones worth reading. */
function labeled(p) {
  return p.tier === 'must' || p.tier === 'worth' || p.standout || p.status === 'Want to go'
    || (p.days || []).length > 0 || p.group === 'today';
}

export default function TripMap({ places, legend, onSelect, onView, focus = null }) {
  // The trip's own pin and the middle the map opens on (tripConfig.js): Mexico City's for Mexico City.
  const { home, center } = useContext(TripConfigContext);
  const box = useRef(null);
  const map = useRef(null);
  const layer = useRef(null);
  const me = useRef(null);
  const [locating, setLocating] = useState(false);
  const [error, setError] = useState('');

  // The map itself, once.
  useEffect(() => {
    if (!box.current || map.current) return undefined;
    const m = L.map(box.current, { zoomControl: true, attributionControl: true }).setView(center, 13);
    L.tileLayer(TILES, {
      maxZoom: 19,
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    }).addTo(m);
    layer.current = L.layerGroup().addTo(m);
    L.circleMarker(home, { radius: 8, className: 'trip-pin trip-pin-home' })
      .bindTooltip('Home', { permanent: true, direction: 'right', className: 'trip-pin-label is-home', offset: [8, 0] })
      .addTo(m);
    const zoomed = () => m.getContainer().classList.toggle('is-close', m.getZoom() >= LABEL_ZOOM);
    m.on('zoomend', zoomed);
    zoomed();
    map.current = m;
    return () => { m.remove(); map.current = null; layer.current = null; };
    // Made once: the screen is keyed by trip, so a map is never carried from one trip's pin to another's.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // What is in view, for the list beside the map — after every pan and zoom.
  useEffect(() => {
    const m = map.current;
    if (!m || !onView) return undefined;
    const report = () => {
      const bounds = m.getBounds();
      onView(new Set(places.filter((p) => bounds.contains([p.lat, p.lon])).map((p) => p.id)));
    };
    m.on('moveend', report);
    report();
    return () => { m.off('moveend', report); };
  }, [places, onView]);

  // Pins, redrawn when the places or their colors change.
  useEffect(() => {
    const group = layer.current;
    if (!group) return;
    group.clearLayers();
    for (const p of places) {
      if (COARSE) {
        L.circleMarker([p.lat, p.lon], { radius: HIT_RADIUS, stroke: false, fillOpacity: 0, className: 'trip-pin-hit' })
          .on('click', () => onSelect(p)).addTo(group);
      }
      const pin = L.circleMarker([p.lat, p.lon], {
        radius: (RADIUS[p.group] || 5) + (COARSE ? 2 : 0),
        className: `trip-pin trip-pin-${p.group}${p.booked ? ' is-booked' : ''}`,
      }).on('click', () => onSelect(p));
      if (labeled(p)) {
        // An element, not the string: Leaflet inserts a string as HTML, and a
        // place's name can come from research rather than the owner (sweep, Nov 5).
        const label = document.createElement('span');
        label.textContent = p.name;
        pin.bindTooltip(label, { permanent: true, direction: 'right', className: 'trip-pin-label', offset: [6, 0] });
      }
      pin.addTo(group);
    }
  }, [places, onSelect]);

  // Bring a chosen set into view: a day's places, say.
  useEffect(() => {
    if (!map.current || !focus?.length) return;
    map.current.fitBounds(L.latLngBounds(focus.map((p) => [p.lat, p.lon])).pad(0.3), { maxZoom: 15 });
  }, [focus]);

  const findMe = useCallback(() => {
    if (!globalThis.navigator?.geolocation || !map.current) return;
    setLocating(true);
    globalThis.navigator.geolocation.getCurrentPosition(
      (pos) => {
        setLocating(false);
        const at = [pos.coords.latitude, pos.coords.longitude];
        if (me.current) me.current.remove();
        me.current = L.circleMarker(at, { radius: 7, className: 'trip-pin trip-pin-me' }).addTo(map.current);
        map.current.setView(at, 15);
      },
      () => { setLocating(false); setError('Could not find where you are — location may be blocked for this site.'); },
      { enableHighAccuracy: true, timeout: 12000, maximumAge: 60000 },
    );
  }, []);

  return (
    <div className="trip-map-wrap">
      <div ref={box} className="trip-map" role="region" aria-label="Map of the places shown" />
      <div className="trip-map-foot">
        <ul className="trip-legend" aria-label="Key">
          {legend.map((g) => (
            <li key={g.id}><span className={`trip-swatch trip-pin-${g.id}`} aria-hidden="true" />{g.label}</li>
          ))}
        </ul>
        <button type="button" className="trip-filter" onClick={findMe} disabled={locating}>
          <Icon name="place" /> {locating ? 'Finding you…' : 'Show me'}
        </button>
      </div>
      {error && <p className="trip-meta" role="status">{error}</p>}
    </div>
  );
}
