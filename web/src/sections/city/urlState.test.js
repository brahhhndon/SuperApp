import { describe, expect, it } from 'vitest';
import { fromSearch, toSearch } from './urlState.js';

const TODAY = '2026-11-14';           // a Saturday
const initial = () => ({
  query: '', date: TODAY, isWeekend: false, borough: 'brooklyn', neighborhood: '',
  neighborhoods: new Set(), zips: new Set(), categories: new Set(), times: new Set(),
  freeOnly: false, paidOnly: false, outdoorOnly: false, indoorOnly: false,
});

describe('the address', () => {
  it('stays empty for the defaults', () => {
    expect(toSearch({ state: initial() }, { today: TODAY })).toBe('');
  });

  it('round-trips every filter, the sort, the view, hidden sources and the open event', () => {
    const state = {
      ...initial(), date: '2026-11-20', borough: 'manhattan',
      neighborhoods: new Set(['williamsburg', 'greenpoint']), zips: new Set(['11222']),
      categories: new Set(['Music', 'Food']), times: new Set(['Evening']),
      freeOnly: true, outdoorOnly: true, query: 'jazz & soul',
    };
    const query = toSearch({ state, sort: 'time', view: 'map', muted: new Set(['Reddit', 'Do NYC']), open: 'k-1' },
      { today: TODAY, defaultBorough: 'brooklyn' });
    const back = fromSearch(`?${query}`, initial(), { today: TODAY });
    expect(back.state).toEqual(state);
    expect(back.sort).toBe('time');
    expect(back.view).toBe('map');
    expect(back.muted).toEqual(new Set(['Reddit', 'Do NYC']));
    expect(back.open).toBe('k-1');
  });

  it('reads short and stable', () => {
    const state = { ...initial(), date: '2026-11-20', categories: new Set(['Music']), freeOnly: true };
    expect(toSearch({ state, view: 'map' }, { today: TODAY })).toBe('d=2026-11-20&c=Music&free=1&view=map');
  });

  it('keeps keys it does not own', () => {
    expect(toSearch({ state: { ...initial(), freeOnly: true } }, { current: '?following=1&free=0', today: TODAY }))
      .toBe('following=1&free=1');
  });

  it('keeps a weekend that began yesterday', () => {
    const back = fromSearch('?d=2026-11-14&wk=1', initial(), { today: '2026-11-15' });
    expect(back.state.date).toBe('2026-11-14');
    expect(back.state.isWeekend).toBe(true);
  });

  it('opens today for a day already past, and ignores what it cannot read', () => {
    const back = fromSearch('?d=2026-10-01&sort=loudest&view=globe&z=abc&free=yes&paid=1&q=' + 'x'.repeat(500),
      initial(), { today: TODAY });
    expect(back.state.date).toBe(TODAY);
    expect(back.sort).toBe('best');
    expect(back.view).toBe('list');
    expect(back.state.zips.size).toBe(0);
    expect(back.state.freeOnly).toBe(false);
    expect(back.state.paidOnly).toBe(true);
    expect(back.state.query).toHaveLength(200);
  });

  it('never says free and paid, or outdoors and indoors, at once', () => {
    const back = fromSearch('?free=1&paid=1&out=1&in=1', initial(), { today: TODAY });
    expect([back.state.freeOnly, back.state.paidOnly, back.state.outdoorOnly, back.state.indoorOnly])
      .toEqual([true, false, true, false]);
  });

  it('writes the open event, bbox, and bf only on the map/split views, and zips only under a neighborhood', () => {
    const q = toSearch({
      state: { ...initial(), zips: new Set(['11222']) },
      view: 'list',
      bbox: [-74.01, 40.68, -73.95, 40.74],
      filterByBounds: true,
      open: 'k-1',
    }, { today: TODAY });
    expect(q).toBe('');

    const mapped = fromSearch('?view=split&bf=1&bbox=-74.01,40.68,-73.95,40.74', initial(), {
      today: TODAY, isDesktop: false, isPhone: true,
    });
    expect(mapped.view).toBe('list');
    expect(mapped.bbox).toBeNull();
    expect(mapped.filterByBounds).toBe(false);

    const tablet = fromSearch('?view=split&bf=1&bbox=-74.01,40.68,-73.95,40.74', initial(), {
      today: TODAY, isDesktop: false, isPhone: false,
    });
    expect(tablet.view).toBe('map');
    expect(tablet.filterByBounds).toBe(true);
    expect(tablet.bbox).toEqual([-74.01, 40.68, -73.95, 40.74]);
  });
});
