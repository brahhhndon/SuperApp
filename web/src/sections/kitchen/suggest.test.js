import { describe, expect, it } from 'vitest';
import { dinnersForTonight, isQuick, suggestWeeknights } from './suggest.js';

const recipe = (id, cookTime, over = {}) => ({ id, title: id, cat: 'Dinner', status: 'Want to try', prepTime: 0, cookTime, passiveTime: 0, ...over });
const BOX = [recipe('soup', 315), recipe('fish', 25), recipe('tacos', 40), recipe('dough', 20, { passiveTime: 90 })];
const ids = (list) => list.map((r) => r.id);

describe('which dinner to offer', () => {
  it('counts waiting, and calls a recipe with no times neither quick nor slow', () => {
    expect(BOX.map((r) => isQuick(r))).toEqual([false, true, true, false]);
    expect(isQuick(recipe('x', 0))).toBe(false);
  });

  it('on a weeknight the quick ones come first on every day of the year', () => {
    for (let day = 1; day <= 5; day += 1) {
      const got = ids(dinnersForTonight({ recipes: BOX, pantry: {}, now: new Date(2026, 11, 27 + day, 17) }));
      expect(new Set(got.slice(0, 2))).toEqual(new Set(['fish', 'tacos']));
      expect(got).toHaveLength(4);
    }
  });

  it('a weekend has until eight: a long one in the morning, not at five', () => {
    const sunday = (hour) => ids(dinnersForTonight({ recipes: BOX, pantry: {}, now: new Date(2026, 11, 27, hour) }));
    const quickFirst = (got, n) => new Set(got.slice(0, n));
    expect(sunday(17).at(-1)).toBe('soup');
    expect(quickFirst(sunday(17), 3)).toEqual(new Set(['fish', 'tacos', 'dough']));
    expect(sunday(9)).toHaveLength(4);
    expect(isQuick(BOX[0], (20 - 9) * 60)).toBe(true);
  });

  it('what was planned lately comes after the other quick ones', () => {
    expect(ids(dinnersForTonight({ recipes: BOX, pantry: {}, recent: ['fish'], now: new Date(2026, 11, 28, 17) })).slice(0, 2)).toEqual(['tacos', 'fish']);
  });

  it('never a dessert or a retired recipe', () => {
    const recipes = [recipe('cake', 30, { cat: 'Dessert' }), recipe('old', 30, { status: 'Retired' })];
    expect(dinnersForTonight({ recipes, pantry: {} })).toEqual([]);
  });

  it('Suggest weeknights skips an evening marked busy', () => {
    const days = [28, 29, 30].map((d) => new Date(2026, 11, d));
    const got = suggestWeeknights({ days, byDate: {}, stripByDate: { '2026-12-29': { has_block: true } }, recipes: BOX, pantry: {} });
    expect(got.map((g) => g.date)).toEqual(['2026-12-28', '2026-12-30']);
  });
});
