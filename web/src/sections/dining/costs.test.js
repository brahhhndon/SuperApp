import { describe, expect, it } from 'vitest';
import { budgetLine, placeCost } from './costs.js';

const place = { id: 7, price_tier: '$$' };
const safe = { safe: 412, payday: '2026-11-12', per_day: 41 };

describe('what a place costs', () => {
  it('is what the bills there came to, once Money has seen one', () => {
    expect(placeCost(place, { places: { 7: { usual: 138.5, visits: 2 } } })).toEqual({ amount: 138.5, how: 'usual', visits: 2 });
  });

  it('is a guess from the price tier before that, and says so', () => {
    expect(placeCost(place, null)).toEqual({ amount: 100, how: 'guess', visits: 0 });
    expect(budgetLine(place, null)).toBe('About $100 for two, a guess from $$');
  });

  it('is nothing at all with no tier and no bills', () => {
    expect(budgetLine({ id: 1, price_tier: null }, null)).toBeNull();
  });
});

describe('against what is safe to spend', () => {
  it('says what it leaves until payday', () => {
    expect(budgetLine(place, { places: { 7: { usual: 138.5, visits: 2 } }, safe }))
      .toBe('Usually $139 here (2 visits) · leaves $274 of the $412 safe to spend until Nov 12');
  });

  it('says when it is more than is safe', () => {
    expect(budgetLine({ id: 9, price_tier: '$$$$' }, { safe }))
      .toBe('About $350 for two, a guess from $$$$ · leaves $62 of the $412 safe to spend until Nov 12');
    expect(budgetLine({ id: 9, price_tier: '$$$$' }, { safe: { ...safe, safe: 120 } }))
      .toBe('About $350 for two, a guess from $$$$ · more than the $120 safe to spend until Nov 12');
    expect(budgetLine(place, { safe: { ...safe, safe: -40 } }))
      .toBe('About $100 for two, a guess from $$ · nothing is safe to spend until Nov 12');
  });

  it('says a night after payday is after payday, rather than weighing it against this pay', () => {
    expect(budgetLine(place, { safe }, '2026-11-15')).toBe('About $100 for two, a guess from $$ · after payday on Nov 12');
    expect(budgetLine(place, { safe }, '2026-11-12')).toMatch(/leaves \$312/);
  });

  it('leaves safe to spend out until a bank is connected', () => {
    expect(budgetLine(place, { places: {}, safe: null })).toBe('About $100 for two, a guess from $$');
  });
});
