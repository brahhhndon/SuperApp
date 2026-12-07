/**
 * The map wrapper against a fake MapLibre: the tile style, the visible
 * credit, the clustered source, and what a tap does. MapLibre needs WebGL,
 * which jsdom has none of; the wrapper is the seam.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest';

const made = vi.hoisted(() => ({ maps: [], controls: [], markers: [], worker: [] }));

vi.mock('maplibre-gl', () => {
  class FakeMap {
    constructor(options) {
      this.options = options;
      this.handlers = {};
      this.sources = {};
      this.layers = [];
      this.calls = [];
      this.touchZoomRotate = { disableRotation: vi.fn() };
      made.maps.push(this);
    }
    on(event, layerOrFn, fn) {
      const key = fn ? `${event}:${layerOrFn}` : event;
      (this.handlers[key] ||= []).push(fn || layerOrFn);
      return this;
    }
    fire(key, arg) { for (const h of this.handlers[key] || []) h(arg); }
    addControl(control, where) { made.controls.push({ control, where }); }
    addSource(id, spec) {
      this.sources[id] = { spec, setData: vi.fn(), getClusterExpansionZoom: vi.fn(async () => 14) };
    }
    getSource(id) { return this.sources[id]; }
    addLayer(layer) { this.layers.push(layer); }
    getCanvas() { return { style: {} }; }
    getZoom() { return 11; }
    easeTo(arg) { this.calls.push(['easeTo', arg]); }
    jumpTo(arg) { this.calls.push(['jumpTo', arg]); }
    fitBounds(b, o) { this.calls.push(['fitBounds', b, o]); }
    resize() {}
    remove() { this.removed = true; }
  }
  class AttributionControl { constructor(o) { this.kind = 'attribution'; this.options = o; } }
  class NavigationControl { constructor(o) { this.kind = 'nav'; this.options = o; } }
  class Marker {
    constructor(o) { this.options = o; made.markers.push(this); }
    setLngLat(p) { this.at = p; return this; }
    addTo() { return this; }
    remove() {}
  }
  return { Map: FakeMap, AttributionControl, NavigationControl, Marker, setWorkerUrl: (u) => made.worker.push(u) };
});
vi.mock('maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url', () => ({ default: '/assets/worker.js' }));
vi.mock('maplibre-gl/dist/maplibre-gl.css', () => ({}));

const { createMap, STYLES } = await import('./mapEngine.js');

beforeEach(() => { made.maps.length = 0; made.controls.length = 0; made.markers.length = 0; });

describe('the map', () => {
  it('uses OpenFreeMap, follows the theme and shows the credit expanded', () => {
    createMap(document.createElement('div'), { light: true });
    createMap(document.createElement('div'), { light: false });
    expect(made.maps[0].options.style).toBe(STYLES.light);
    expect(made.maps[1].options.style).toBe(STYLES.dark);
    expect(STYLES.light).toMatch(/^https:\/\/tiles\.openfreemap\.org\/styles\//);
    expect(made.maps[0].options.attributionControl).toBe(false);          // replaced by the expanded one
    const credit = made.controls.find((c) => c.control.kind === 'attribution');
    expect(credit.control.options).toEqual({ compact: false });
    expect(made.worker).toContain('/assets/worker.js');
  });

  it('draws clustered pins once the style loads, and keeps pins set before that', () => {
    const map = createMap(document.createElement('div'));
    const fake = made.maps[0];
    const pins = { type: 'FeatureCollection', features: [{ type: 'Feature', geometry: { type: 'Point', coordinates: [-73.9, 40.7] }, properties: { id: 'p', count: 1 } }] };
    map.setPins(pins);
    fake.fire('load');
    const source = fake.getSource('city-events');
    expect(source.spec).toMatchObject({ type: 'geojson', cluster: true });
    expect(source.setData).toHaveBeenLastCalledWith(pins);
    expect(fake.layers.map((l) => l.id)).toEqual(['city-clusters', 'city-cluster-count', 'city-pins', 'city-pin-count']);
  });

  it('opens a pin and zooms into a cluster', async () => {
    const onPick = vi.fn();
    createMap(document.createElement('div'), { onPick });
    const fake = made.maps[0];
    fake.fire('load');
    fake.fire('click:city-pins', { features: [{ properties: { id: 'place-1' } }] });
    expect(onPick).toHaveBeenCalledWith('place-1');
    fake.fire('click:city-clusters', { features: [{ properties: { cluster_id: 7 }, geometry: { coordinates: [-73.9, 40.7] } }] });
    await Promise.resolve(); await Promise.resolve();
    expect(fake.getSource('city-events').getClusterExpansionZoom).toHaveBeenCalledWith(7);
    expect(fake.calls).toContainEqual(['easeTo', { center: [-73.9, 40.7], zoom: 14 }]);
  });

  it('frames a single place at street level, and shows you', () => {
    const map = createMap(document.createElement('div'));
    const fake = made.maps[0];
    map.fit([[-73.9, 40.7], [-73.9, 40.7]]);
    map.fit([[-74, 40.6], [-73.9, 40.7]]);
    expect(fake.calls[0]).toEqual(['jumpTo', { center: [-73.9, 40.7], zoom: 15 }]);
    expect(fake.calls[1][0]).toBe('fitBounds');
    map.showMe([-73.95, 40.68]);
    expect(made.markers[0].at).toEqual([-73.95, 40.68]);
    expect(made.markers[0].options.element.getAttribute('aria-label')).toBe('You are here');
    map.destroy();
    expect(fake.removed).toBe(true);
  });
});
