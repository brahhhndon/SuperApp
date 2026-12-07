import { describe, expect, it } from 'vitest';
import { applyHeard, fromSaved, isSearch, nameFor, savable, understand, whenOf } from './find.js';

const TUESDAY = '2026-11-03';
const base = () => ({
  query: '', date: TUESDAY, isWeekend: false, borough: 'brooklyn', neighborhood: '',
  neighborhoods: new Set(), zips: new Set(), categories: new Set(), times: new Set(),
  freeOnly: false, paidOnly: false, outdoorOnly: false, indoorOnly: false,
});
const places = {
  neighborhoods: [{ key: 'williamsburg', label: 'Williamsburg' }, { key: 'park-slope', label: 'Park Slope' }],
  boroughs: [{ key: 'brooklyn', label: 'Brooklyn' }, { key: 'manhattan', label: 'Manhattan' }],
};

describe('saving a search', () => {
  it('keeps the day as a word, so "this weekend" means the coming one when tapped', () => {
    // The app's weekend starts on Friday (lib.js weekendStart).
    const saved = savable({ ...base(), date: '2026-11-06', isWeekend: true, freeOnly: true }, TUESDAY);
    expect(saved.when).toBe('weekend');
    const later = fromSaved(saved, base(), '2026-11-10');
    expect([later.date, later.isWeekend, later.freeOnly]).toEqual(['2026-11-13', true, true]);
  });

  it('keeps no day for a search made while looking at some other date', () => {
    expect(whenOf({ ...base(), date: '2026-11-20' }, TUESDAY)).toBe('');
    const back = fromSaved(savable({ ...base(), date: '2026-11-20' }, TUESDAY), { ...base(), date: '2026-11-05' }, TUESDAY);
    expect(back.date).toBe('2026-11-05');
  });

  it('saves and restores the chip sets', () => {
    const state = { ...base(), categories: new Set(['Music', 'Arts']), neighborhoods: new Set(['williamsburg']) };
    const back = fromSaved(savable(state, TUESDAY), base(), TUESDAY);
    expect([...back.categories].sort()).toEqual(['Arts', 'Music']);
    expect([...back.neighborhoods]).toEqual(['williamsburg']);
  });

  it('is worth saving with a filter or the weekend', () => {
    expect(isSearch(base())).toBe(false);
    expect(isSearch({ ...base(), isWeekend: true })).toBe(true);
  });

  it('offers a name', () => {
    const state = { ...base(), freeOnly: true, categories: new Set(['Music']), neighborhoods: new Set(['williamsburg']),
      isWeekend: true, date: '2026-11-06' };
    expect(nameFor(state, places.neighborhoods, TUESDAY)).toBe('Free music, Williamsburg, this weekend');
  });
});

describe('understand: search in words', () => {
  it('reads "free music this weekend in Williamsburg"', () => {
    const heard = understand('free music this weekend in Williamsburg', places);
    expect(heard.said).toEqual(['Free', 'Music', 'Williamsburg', 'This weekend']);
    const next = applyHeard(heard.set, base(), TUESDAY);
    expect([next.freeOnly, [...next.categories], [...next.neighborhoods], next.isWeekend, next.date, next.query])
      .toEqual([true, ['Music'], ['williamsburg'], true, '2026-11-06', '']);
  });

  it('reads tonight as today in the evening', () => {
    const next = applyHeard(understand('comedy tonight', places).set, { ...base(), date: '2026-11-09' }, TUESDAY);
    expect([next.date, [...next.times], [...next.categories]]).toEqual([TUESDAY, ['Evening'], ['Comedy']]);
  });

  it('a new borough clears the old one’s neighborhoods', () => {
    const state = { ...base(), neighborhoods: new Set(['williamsburg']) };
    const next = applyHeard(understand('jazz in manhattan', places).set, state, TUESDAY);
    expect([next.borough, next.neighborhoods.size]).toEqual(['manhattan', 0]);
  });

  it('free and paid in one breath cancel out', () => {
    expect(understand('free or paid', places)).toBeNull();
  });

  it('understands nothing in a plain search', () => {
    expect(understand('Brooklyn Bowl', { neighborhoods: [], boroughs: [] })).toBeNull();
  });
});
