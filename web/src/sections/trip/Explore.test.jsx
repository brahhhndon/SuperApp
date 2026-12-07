/**
 * The explorer: one set of filters behind the list and the map, and a pin or
 * a row opening the place's sheet. Leaflet is replaced by a recorder — jsdom
 * has no layout, so what is checked is what this code decides: which places,
 * in what order, in which color, and what a tap opens.
 */
import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const drawn = [];

const view = { inside: null, handlers: {}, zoom: 13, container: null };

vi.mock('leaflet', () => {
  const group = () => ({ isGroup: true, addTo() { return this; }, clearLayers: () => { drawn.length = 0; } });
  const marker = (at, options) => {
    const pin = { at, options, click: null, label: null };
    return {
      on(event, fn) { if (event === 'click') pin.click = fn; return this; },
      bindTooltip(text, opts) { pin.label = { text, opts }; return this; },
      // Only pins drawn into the places layer count; Home goes on the map itself.
      addTo(target) { if (target?.isGroup) drawn.push(pin); return this; },
      remove() {},
    };
  };
  const map = () => {
    view.container = document.createElement('div');
    return {
      setView() { return this; }, fitBounds() { return this; }, invalidateSize() {}, remove() {},
      on(event, fn) { view.handlers[event] = fn; return this; },
      off(event) { delete view.handlers[event]; return this; },
      getZoom: () => view.zoom,
      getContainer: () => view.container,
      getBounds: () => ({ contains: ([lat]) => (view.inside ? view.inside(lat) : true) }),
    };
  };
  const api = {
    map, layerGroup: group, circleMarker: marker,
    tileLayer: () => ({ addTo() { return this; } }),
    latLngBounds: () => ({ pad() { return this; } }),
  };
  return { default: api, ...api };
});
vi.mock('leaflet/dist/leaflet.css', () => ({}));

import Explore from './Explore.jsx';

function place(name, extra = {}) {
  return { id: name, url: `https://www.notion.so/${name}`, name, lat: 19.41, lon: -99.17, type: 'Restaurants',
    kind: 'eat', tier: 'worth', standout: false, rec: 'research', lists: [], from: ['Research'], neighborhood: 'Condesa',
    zone: 'Condesa (home)', days: [], booked: false, open: 'unknown', status: null, km: 1, friends: [], ...extra };
}

const PLACES = [
  place('Research Must', { tier: 'must', score: 9, km: 4 }),
  place('Avery alone', { rec: 'lead', lists: ['Avery'], from: ['Avery'], km: 0.5,
    friends: [{ who: 'Avery', said: 'Get the suadero.' }] }),
  place('All three', { rec: 'all3', lists: ['Avery', 'Blake', 'Casey'], type: 'Bars & cantinas', open: 'open',
    days: ['2026-10-27'], booked: true, zone: 'Roma Norte' }),
  place('Blake and Casey', { rec: 'two', lists: ['Blake', 'Casey'], type: 'Cafés', status: 'Want to go' }),
  place('Unrated walk-in', { tier: 'none', rec: 'one', lists: ['Casey'], from: ['Casey'] }),
];

beforeEach(() => {
  drawn.length = 0;
  view.inside = null;
  view.zoom = 13;
  globalThis.localStorage?.clear();
});

const show = (props = {}) => {
  const onOpen = vi.fn();
  render(<Explore places={PLACES} error="" todayIso="2026-10-16" tripDays={['2026-10-27', '2026-10-28']}
    onOpen={onOpen} {...props} />);
  return onOpen;
};
const names = () => within(screen.getByRole('list', { name: 'Places' })).getAllByRole('listitem')
  .map((li) => li.querySelector('.trip-result-name')?.firstChild?.textContent);

describe('the list', () => {
  it('opens on the top places, friends first and Avery breaking ties', () => {
    show();
    expect(names()).toEqual(['All three', 'Blake and Casey', 'Avery alone', 'Research Must']);
    expect(screen.getByText('4 places')).toBeInTheDocument();
  });

  it('all, then by what it is and whose list it is on', async () => {
    show();
    await userEvent.click(screen.getByRole('button', { name: 'All' }));
    expect(names()).toHaveLength(5);
    await userEvent.click(screen.getByRole('button', { name: 'Drink & dance' }));
    expect(names()).toEqual(['All three']);
    await userEvent.click(screen.getByRole('button', { name: 'Everything' }));
    await userEvent.click(screen.getByRole('button', { name: 'Casey' }));
    expect(names()).toEqual(['All three', 'Blake and Casey', 'Unrated walk-in']);
  });

  it('saved is Notion’s Want to go', async () => {
    show();
    await userEvent.click(screen.getByRole('button', { name: '♥ Saved' }));
    expect(names()).toEqual(['Blake and Casey']);
  });

  it('searches what friends said, not just names', async () => {
    show();
    await userEvent.type(screen.getByRole('searchbox', { name: 'Search places' }), 'suadero');
    expect(names()).toEqual(['Avery alone']);
  });

  it('sorts by rating, or by distance from home', async () => {
    show();
    await userEvent.selectOptions(screen.getByRole('combobox'), 'best');
    expect(names()[0]).toBe('Research Must');
    await userEvent.selectOptions(screen.getByRole('combobox'), 'home');
    expect(names()[0]).toBe('Avery alone');
  });

  it('remembers the filters on this phone', async () => {
    const first = show();
    await userEvent.click(screen.getByRole('button', { name: '♥ Saved' }));
    expect(first).not.toHaveBeenCalled();
    const kept = JSON.parse(globalThis.localStorage.getItem('trip.explore.v1'));
    expect(kept.scope).toBe('saved');
  });

  it('a row opens the place', async () => {
    const onOpen = show();
    await userEvent.click(screen.getByRole('button', { name: /Avery alone/ }));
    expect(onOpen).toHaveBeenCalledWith(expect.objectContaining({ id: 'Avery alone' }));
  });
});

describe('with no signal', () => {
  it('shows the last list this phone saw, says so, and forgets open-now', async () => {
    const { rememberPlaces, recallPlaces } = await import('./lib.js');
    rememberPlaces([{ ...PLACES[2], open: 'open' }]);
    const kept = recallPlaces();
    expect(kept.places[0].open).toBe('unknown');
    const onOpen = vi.fn();
    render(<Explore places={kept.places} error="" offline={kept.saved} todayIso="2026-10-16" tripDays={[]} onOpen={onOpen} />);
    expect(screen.getByText('No connection.')).toBeInTheDocument();
    expect(names()).toEqual(['All three']);
  });
});

describe('the map', () => {
  it('pins exactly what the list shows, colored by friends, and a pin opens the place', async () => {
    const onOpen = show();
    await userEvent.click(screen.getByRole('button', { name: 'Map' }));
    await waitFor(() => expect(drawn).toHaveLength(4));
    const all3 = drawn.find((p) => p.options.className.includes('trip-pin-all3'));
    expect(all3.options.className).toContain('is-booked');
    all3.click();
    expect(onOpen).toHaveBeenCalledWith(expect.objectContaining({ name: 'All three' }));
  });

  it('a filter narrows the pins as it narrows the list', async () => {
    show();
    await userEvent.click(screen.getByRole('button', { name: 'Map' }));
    await waitFor(() => expect(drawn).toHaveLength(4));
    await userEvent.click(screen.getByRole('button', { name: 'Open now' }));
    await waitFor(() => expect(drawn).toHaveLength(1));
  });

  it('names the places worth reading, and only from street level in', async () => {
    show();
    await userEvent.click(screen.getByRole('button', { name: 'Map' }));
    await waitFor(() => expect(drawn).toHaveLength(4));
    // Each label is an element holding the name as text, never markup.
    const labels = drawn.filter((p) => p.label).map((p) => p.label.text.textContent).sort();
    expect(labels).toEqual(['All three', 'Avery alone', 'Blake and Casey', 'Research Must']);
    expect(view.container.classList.contains('is-close')).toBe(false);
    view.zoom = 16;
    view.handlers.zoomend();
    expect(view.container.classList.contains('is-close')).toBe(true);
  });

  it('lists what is in view, and moving the map changes it', async () => {
    show();
    await userEvent.click(screen.getByRole('button', { name: 'Map' }));
    const list = await screen.findByRole('list', { name: 'Places in view' });
    await waitFor(() => expect(within(list).getAllByRole('listitem')).toHaveLength(4));
    // Pan so that nothing at lat 19.41 is inside.
    view.inside = (lat) => lat > 19.5;
    act(() => view.handlers.moveend());
    await waitFor(() => expect(within(list).queryAllByRole('listitem')).toHaveLength(0));
    expect(screen.getByText(/0 in view/)).toBeInTheDocument();
  });

  it('by rating instead', async () => {
    show();
    await userEvent.click(screen.getByRole('button', { name: 'Map' }));
    await userEvent.click(await screen.findByRole('button', { name: 'By rating' }));
    await waitFor(() => expect(drawn.some((p) => p.options.className.includes('trip-pin-must'))).toBe(true));
  });
});
