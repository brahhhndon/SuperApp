import { AttributionControl, Map as MapLibre, Marker, NavigationControl, setWorkerUrl } from 'maplibre-gl';
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url';
import 'maplibre-gl/dist/maplibre-gl.css';

/**
 * The only file that touches the map library (MapLibre GL JS), so the map
 * screen is tested in jsdom against a fake of this module, and the library
 * arrives only with the map (CityMap is lazy, and this with it).
 *
 * Tiles: OpenFreeMap (openfreemap.org), vector tiles of OpenStreetMap with
 * "no limits on the number of map views or requests", no key, no
 * registration, no cookies; attribution required. The TileJSON carries it
 * ("OpenFreeMap © OpenMapTiles Data from OpenStreetMap") and MapLibre's
 * attribution control shows it, expanded, on the map. Positron for a light
 * screen, Dark for a dark one, so the map follows the theme without a filter.
 *
 * Pins are a clustered GeoJSON source drawn in the section's own colors,
 * read from the tokens at creation (canvas-normalized, since the tokens may
 * be written in a color space MapLibre's parser doesn't read).
 */

setWorkerUrl(workerUrl);

export const STYLES = {
  light: 'https://tiles.openfreemap.org/styles/positron',
  dark: 'https://tiles.openfreemap.org/styles/dark',
};
const FONT = ['Noto Sans Bold'];
const SOURCE = 'city-events';

/** A token's color as rgb(), whatever space it was written in. */
function tokenColor(el, name, fallback) {
  try {
    if (!getComputedStyle(el).getPropertyValue(name).trim()) return fallback;
    const probe = document.createElement('span');
    probe.style.color = `var(${name})`;
    el.appendChild(probe);
    const resolved = getComputedStyle(probe).color;
    probe.remove();
    const canvas = document.createElement('canvas');
    canvas.width = 1; canvas.height = 1;
    const ctx = canvas.getContext('2d');
    if (!ctx) return fallback;
    ctx.fillStyle = resolved;
    ctx.fillRect(0, 0, 1, 1);
    const [r, g, b] = ctx.getImageData(0, 0, 1, 1).data;
    return `rgb(${r}, ${g}, ${b})`;
  } catch {
    return fallback;
  }
}

/**
 * Make the map in `container`. Returns a controller:
 *   setPins(collection)   replace the pins (a GeoJSON FeatureCollection from mapData.pinsFor)
 *   setHighlighted(id)    highlight one place pin without recreating the map
 *   fit(bounds)           frame [[w, s], [e, n]]
 *   showMe([lon, lat])    a "you are here" dot, and center on it
 *   destroy()
 * `onPick(placeId)` is called when a single pin is tapped; a cluster zooms in.
 * `onBoundsChange([w, s, e, n])` is called on `moveend` with the visible bounds.
 */
export function createMap(container, { light = false, center, zoom = 12, onPick, onBoundsChange } = {}) {
  const accent = tokenColor(container, '--accent', 'rgb(0, 122, 255)');
  const ink = tokenColor(container, '--on-fill', 'rgb(255, 255, 255)');
  const ring = tokenColor(container, '--surface', 'rgb(20, 20, 20)');
  const map = new MapLibre({
    container,
    style: light ? STYLES.light : STYLES.dark,
    center,
    zoom,
    attributionControl: false,
    // Pinch and drag move the map; a one-finger scroll on the page still
    // scrolls the page past it (cooperative gestures would ask for two).
    dragRotate: false,
    pitchWithRotate: false,
    touchPitch: false,
  });
  map.touchZoomRotate.disableRotation();
  map.addControl(new AttributionControl({ compact: false }), 'bottom-right');
  map.addControl(new NavigationControl({ showCompass: false }), 'top-right');

  let pending = { type: 'FeatureCollection', features: [] };
  let ready = false;
  let me = null;
  let highlighted = null;

  const applyHighlight = () => {
    if (!ready || typeof map.setPaintProperty !== 'function') return;
    if (highlighted) {
      map.setPaintProperty('city-pins', 'circle-radius', [
        'case',
        ['==', ['get', 'id'], highlighted],
        ['case', ['>', ['get', 'count'], 1], 17, 13],
        ['case', ['>', ['get', 'count'], 1], 12, 8],
      ]);
      map.setPaintProperty('city-pins', 'circle-stroke-width', [
        'case',
        ['==', ['get', 'id'], highlighted],
        3.5,
        2,
      ]);
      map.setPaintProperty('city-pins', 'circle-stroke-color', [
        'case',
        ['==', ['get', 'id'], highlighted],
        ink,
        ring,
      ]);
    } else {
      map.setPaintProperty('city-pins', 'circle-radius', ['case', ['>', ['get', 'count'], 1], 12, 8]);
      map.setPaintProperty('city-pins', 'circle-stroke-width', 2);
      map.setPaintProperty('city-pins', 'circle-stroke-color', ring);
    }
  };

  map.on('load', () => {
    map.addSource(SOURCE, { type: 'geojson', data: pending, cluster: true, clusterRadius: 44, clusterMaxZoom: 15 });
    map.addLayer({
      id: 'city-clusters', type: 'circle', source: SOURCE, filter: ['has', 'point_count'],
      paint: {
        'circle-color': accent,
        'circle-radius': ['step', ['get', 'point_count'], 16, 10, 20, 40, 26],
        'circle-stroke-width': 2, 'circle-stroke-color': ring,
      },
    });
    map.addLayer({
      id: 'city-cluster-count', type: 'symbol', source: SOURCE, filter: ['has', 'point_count'],
      layout: { 'text-field': ['get', 'point_count_abbreviated'], 'text-font': FONT, 'text-size': 13 },
      paint: { 'text-color': ink },
    });
    map.addLayer({
      id: 'city-pins', type: 'circle', source: SOURCE, filter: ['!', ['has', 'point_count']],
      paint: {
        'circle-color': accent,
        // A pin placed by a search rather than the listing is drawn hollow-ish: approximate.
        'circle-opacity': ['case', ['==', ['get', 'approximate'], 1], 0.6, 1],
        'circle-radius': ['case', ['>', ['get', 'count'], 1], 12, 8],
        'circle-stroke-width': 2, 'circle-stroke-color': ring,
      },
    });
    map.addLayer({
      id: 'city-pin-count', type: 'symbol', source: SOURCE, filter: ['all', ['!', ['has', 'point_count']], ['>', ['get', 'count'], 1]],
      layout: { 'text-field': ['get', 'label'], 'text-font': FONT, 'text-size': 12 },
      paint: { 'text-color': ink },
    });
    ready = true;
    map.getSource(SOURCE).setData(pending);
    applyHighlight();
  });

  if (typeof onBoundsChange === 'function') {
    map.on('moveend', () => {
      const bounds = map.getBounds?.()?.toArray?.()?.flat?.();
      if (Array.isArray(bounds) && bounds.length === 4 && bounds.every(Number.isFinite)) {
        onBoundsChange(bounds);
      }
    });
  }

  map.on('click', 'city-clusters', async (e) => {
    const feature = e.features?.[0];
    if (!feature) return;
    const zoomTo = await map.getSource(SOURCE).getClusterExpansionZoom(feature.properties.cluster_id);
    map.easeTo({ center: feature.geometry.coordinates, zoom: zoomTo });
  });
  map.on('click', 'city-pins', (e) => {
    const id = e.features?.[0]?.properties?.id;
    if (id && onPick) onPick(id);
  });
  for (const layer of ['city-clusters', 'city-pins']) {
    map.on('mouseenter', layer, () => { map.getCanvas().style.cursor = 'pointer'; });
    map.on('mouseleave', layer, () => { map.getCanvas().style.cursor = ''; });
  }

  return {
    setPins(collection) {
      pending = collection;
      if (ready) map.getSource(SOURCE)?.setData(collection);
    },
    setHighlighted(placeId) {
      highlighted = placeId || null;
      applyHighlight();
    },
    fit(bounds) {
      if (!bounds) return;
      const [[w, s], [e, n]] = bounds;
      if (w === e && s === n) map.jumpTo({ center: [w, s], zoom: 15 });
      else map.fitBounds(bounds, { padding: 48, maxZoom: 15, duration: 0 });
    },
    showMe(point) {
      if (!me) {
        const dot = document.createElement('span');
        dot.className = 'city-map-me';
        dot.setAttribute('aria-label', 'You are here');
        me = new Marker({ element: dot });
      }
      me.setLngLat(point).addTo(map);
      map.easeTo({ center: point, zoom: Math.max(map.getZoom(), 14) });
    },
    resize() { map.resize(); },
    destroy() { me?.remove(); map.remove(); },
  };
}
