import { useEffect, useMemo, useRef, useState } from 'react';
import Icon from '../../../shared/Icon.jsx';
import * as api from '../api.js';
import { createMap } from './mapEngine.js';
import { NYC_CENTER, boundsOf, countNear, pinsFor, venuesToLocate, withPins } from '../mapData.js';

/**
 * The results on a map (docs/specs/nyc-today.md: "List | Map toggle"; on a
 * desktop it sits beside the list). The same events the list shows, through
 * the same filters: one pin per place, clustered, and a tapped pin opens its
 * events in a sheet (`onPick` hands them up).
 *
 * Most events arrive with a point (the listing's, or the venue's from an
 * earlier lookup). The rest are sent to `/venues/locate` once; the server
 * looks each venue up a second apart and says how many are still waiting,
 * so this asks again a few times, a few seconds apart, and then stops.
 *
 * "Near me" asks the browser where you are only when it is tapped.
 */
const RETRY_MS = 5000;
const RETRIES = 3;

function prefersLight() {
  const theme = document.documentElement.getAttribute('data-theme');
  if (theme === 'light' || theme === 'dark') return theme === 'light';
  return Boolean(globalThis.matchMedia?.('(prefers-color-scheme: light)')?.matches);
}

const pinKey = (v) => `${v.venue.toLowerCase()}|${v.address.toLowerCase()}`;

export default function CityMap({
  events,
  found: foundProp = null,
  onFoundPins = null,
  onPick,
  me,
  onMe,
  highlightedPlaceId = null,
  filterByBounds = false,
  onToggleFilterByBounds,
  pendingBounds = null,
  onSearchArea,
  onBoundsChange,
  bounds = null,
}) {
  const box = useRef(null);
  const engine = useRef(null);
  const ignoreMove = useRef(false);
  const [localFound, setLocalFound] = useState(() => new Map());
  const found = foundProp ?? localFound;
  const [pending, setPending] = useState(0);
  const [locating, setLocating] = useState(false);
  const [note, setNote] = useState('');

  const placedEvents = useMemo(() => withPins(events, found), [events, found]);
  const pins = useMemo(() => pinsFor(placedEvents), [placedEvents]);
  const pick = useRef(null);
  const boundsCb = useRef(null);
  useEffect(() => {
    pick.current = (id) => { const list = pins.places.get(id); if (list?.length) onPick(list); };
    boundsCb.current = (next) => { if (!ignoreMove.current) onBoundsChange?.(next); };
  });

  // The map itself, once.
  useEffect(() => {
    if (!box.current || engine.current) return undefined;
    const map = createMap(box.current, {
      light: prefersLight(),
      center: NYC_CENTER,
      zoom: 11,
      onPick: (id) => pick.current?.(id),
      onBoundsChange: (next) => boundsCb.current?.(next),
    });
    engine.current = map;
    return () => { map.destroy(); engine.current = null; };
  }, []);

  // Pins, redrawn when what is shown changes; framed when the set of places does
  // (unless an explicit map area is already active, so panning never snaps back).
  const placeIds = [...pins.places.keys()].sort().join(';');
  const framed = useRef('');
  const hasBounds = Array.isArray(bounds) && bounds.length === 4;
  useEffect(() => {
    const map = engine.current;
    if (!map) return;
    map.setPins(pins.collection);
    if (!framed.current && hasBounds) {
      framed.current = placeIds || '__bounds__';
      ignoreMove.current = true;
      try {
        map.fit([[bounds[0], bounds[1]], [bounds[2], bounds[3]]]);
      } finally {
        ignoreMove.current = false;
      }
    } else if (!hasBounds && placeIds && placeIds !== framed.current && !me) {
      framed.current = placeIds;
      ignoreMove.current = true;
      try {
        map.fit(boundsOf(pins.collection.features.map((f) => f.geometry.coordinates)));
      } finally {
        ignoreMove.current = false;
      }
    }
  }, [pins, placeIds, me, hasBounds, bounds]);

  // Highlighted pin follows card hover/focus or active selection without recreating the map.
  useEffect(() => {
    engine.current?.setHighlighted?.(highlightedPlaceId || null);
  }, [highlightedPlaceId]);

  // Venues without a point: asked about once, then again while the server is still looking.
  useEffect(() => {
    const wanted = venuesToLocate(placedEvents).filter((v) => !found.has(pinKey(v)));
    if (!wanted.length) return undefined;
    let live = true;
    let timer = 0;
    let tries = 0;
    const ask = async () => {
      try {
        const answer = await api.locateVenues(wanted);
        if (!live) return;
        const pinsBack = answer?.pins || [];
        const got = wanted.map((v, i) => [pinKey(v), pinsBack[i]]).filter(([, p]) => p);
        if (got.length) {
          if (onFoundPins) onFoundPins(got);
          else setLocalFound((m) => new Map([...m, ...got]));
        }
        const waiting = Number(answer?.pending) || 0;
        setPending(waiting);
        if (waiting > 0 && got.length < wanted.length && tries < RETRIES) {
          tries += 1;
          timer = setTimeout(ask, RETRY_MS);
        }
      } catch {
        if (live) setPending(0);              /* the pins it has are still right */
      }
    };
    ask();
    return () => { live = false; clearTimeout(timer); };
    // Asked when the events change, not when a found pin is laid on them.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [events]);

  const findMe = () => {
    const geo = globalThis.navigator?.geolocation;
    if (!geo) { setNote('This browser can’t share where you are.'); return; }
    setLocating(true);
    setNote('');
    geo.getCurrentPosition(
      (pos) => {
        setLocating(false);
        const point = [pos.coords.longitude, pos.coords.latitude];
        onMe(point);
        engine.current?.showMe(point);
      },
      () => {
        setLocating(false);
        setNote('Couldn’t find where you are. Location may be off for this site.');
      },
      { enableHighAccuracy: true, timeout: 12000, maximumAge: 60000 },
    );
  };

  const near = me ? countNear(placedEvents, me, 1) : null;
  // "Placing more" only while the server is still looking for something shown.
  const placing = pending > 0 && venuesToLocate(placedEvents).length > 0;
  return (
    <div className="city-map-wrap">
      <div ref={box} className="city-map" role="region" aria-label="Map of the events shown" />
      <div className="city-map-controls">
        <button
          type="button"
          className={`city-map-toggle${filterByBounds ? ' is-on' : ''}`}
          aria-pressed={Boolean(filterByBounds)}
          onClick={() => onToggleFilterByBounds?.()}
        >
          Filter as map moves
        </button>
        {!filterByBounds && pendingBounds && (
          <button
            type="button"
            className="btn city-map-search-area"
            onClick={() => onSearchArea?.(pendingBounds)}
          >
            Search this area
          </button>
        )}
      </div>
      <div className="city-map-foot">
        <p className="city-map-note" aria-live="polite">
          {pins.placed} of {events.length} on the map
          {pins.unplaced > 0 && (placing ? ' · placing more…' : ` · ${pins.unplaced} without a place`)}
          {near !== null && ` · ${near} within a mile of you`}
        </p>
        <button type="button" className="btn" onClick={findMe} disabled={locating}>
          <Icon name="place" /> {locating ? 'Finding you…' : 'Near me'}
        </button>
      </div>
      {note && <p className="city-map-note" role="status">{note}</p>}
    </div>
  );
}
