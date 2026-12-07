/**
 * The pure helpers behind a recipe card. Nothing executed them before.
 *
 * The coverage bar's color used to come from here, by band; it is one color
 * now and `coverageWords` says the rest.
 */

import { describe, expect, it } from 'vitest';

import { computeCoverage, coverageWords, splitSteps, statusClass, stars } from './utils.js';

describe('coverageWords', () => {
  // The bar is one color now; the words say how ready the recipe is, so a
  // reader never has to learn what blue, purple or salmon meant.
  it('says a full larder in words', () => {
    expect(coverageWords({ have: 6, total: 6 })).toBe('All 6 on hand');
    expect(coverageWords({ have: 6, total: 6 }, 'ingredients')).toBe('All 6 ingredients on hand');
  });

  it('says an empty one in words', () => {
    expect(coverageWords({ have: 0, total: 7 })).toBe('None of 7 on hand');
  });

  it('counts the rest', () => {
    expect(coverageWords({ have: 3, total: 7 })).toBe('Have 3 of 7');
    expect(coverageWords({ have: 3, total: 7 }, 'ingredients')).toBe('Have 3 of 7 ingredients');
  });
});

describe('computeCoverage', () => {
  const pantry = { veg: ['onion'], protein: ['chicken thighs'], pantry: ['olive oil', 'salt'] };

  it('is null without a recipe or a pantry', () => {
    expect(computeCoverage(null, pantry)).toBeNull();
    expect(computeCoverage({ ingredients: 'x' }, null)).toBeNull();
    expect(computeCoverage({}, pantry)).toBeNull();
  });

  it('counts lines the pantry covers', () => {
    const recipe = { ingredients: '1 onion, diced\n2 chicken thighs\n1 aubergine' };
    const c = computeCoverage(recipe, pantry);
    expect(c.total).toBe(3);
    expect(c.have).toBe(2);
    expect(c.pct).toBe(67);
  });

  it('ignores section headers rather than counting them as ingredients', () => {
    // "Dough:" is not something you can be missing.
    const withHeaders = { ingredients: 'Dough:\n1 onion, diced\nFilling:\n1 aubergine' };
    const plain = { ingredients: '1 onion, diced\n1 aubergine' };
    expect(computeCoverage(withHeaders, pantry).total)
      .toBe(computeCoverage(plain, pantry).total);
  });

  it('is null when no line has anything substantive to match', () => {
    // "salt to taste" is not that: salt is a staple in the pantry above, so it
    // counts as covered. Water is the honest example of a line with nothing to
    // be missing.
    expect(computeCoverage({ ingredients: 'water' }, pantry)).toBeNull();
  });

  it('counts a staple as had rather than ignoring it', () => {
    // Staples alone are a meaningful baseline — you always have salt — which
    // is what separates this from MakeSomethingTab is shopping filter.
    const c = computeCoverage({ ingredients: 'salt to taste' }, pantry);
    expect(c).toEqual({ have: 1, total: 1, pct: 100 });
  });
});

describe('splitSteps', () => {
  it('splits one step per line', () => {
    expect(splitSteps('Chop.\nFry.\nServe.')).toEqual(['Chop.', 'Fry.', 'Serve.']);
  });

  it('strips numbering the list will render itself', () => {
    expect(splitSteps('1. Chop.\n2) Fry.')).toEqual(['Chop.', 'Fry.']);
  });

  it('keeps hand-typed steps without numbering', () => {
    expect(splitSteps('Chop the onion.')).toEqual(['Chop the onion.']);
  });

  it('drops blank lines and handles nothing at all', () => {
    expect(splitSteps('A.\n\n\nB.')).toEqual(['A.', 'B.']);
    expect(splitSteps('')).toEqual([]);
    expect(splitSteps(null)).toEqual([]);
  });

  it('does not eat a number that is part of the step', () => {
    expect(splitSteps('Heat to 200C for 30 minutes')).toEqual(['Heat to 200C for 30 minutes']);
  });
});

describe('statusClass and stars', () => {
  it('maps each known status to its own class', () => {
    const known = ['In rotation', 'Make this week', 'Want to try', 'Idea', 'Retired'];
    expect(new Set(known.map(statusClass)).size).toBe(known.length);
  });

  it('falls back rather than returning nothing for an unknown status', () => {
    expect(statusClass('Whatever')).toBe('s-idea');
  });

  it('renders a rating out of five, and nothing for unrated', () => {
    expect(stars(3)).toBe('★★★☆☆');
    expect(stars(0)).toBe('');
    expect(stars(5)).toBe('★★★★★');
  });
});

describe('cook mode helpers', async () => {
  const { scaleLine, formatAmount, timerName, ingredientsIn } = await import('./utils.js');

  it('scales the leading amount, and only that', () => {
    expect(scaleLine('1 1/2 cups flour', 2)).toBe('3 cups flour');
    expect(scaleLine('½ tsp salt', 2)).toBe('1 tsp salt');
    expect(scaleLine('2-3 cloves garlic', 0.5)).toBe('1–1½ cloves garlic');
    // A hyphen between a whole number and a fraction is one amount, not a range.
    expect(scaleLine('1-1/2 cups flour', 2)).toBe('3 cups flour');
    expect(scaleLine('1-1/2 to 2 cups milk', 2)).toBe('3–4 cups milk');
    expect(scaleLine('3 eggs', 0.5)).toBe('1½ eggs');
    expect(scaleLine('1 (14 oz) can tomatoes', 2)).toBe('2 (14 oz) can tomatoes');
    expect(scaleLine('Salt to taste', 2)).toBe('Salt to taste');
    expect(scaleLine('Sauce:', 2)).toBe('Sauce:');
    expect(scaleLine('2 lb chicken', 1)).toBe('2 lb chicken');
    expect(formatAmount(1 / 3)).toBe('⅓');
    expect(formatAmount(2.4)).toBe('2.4');
  });

  it('names a timer after its step', () => {
    expect(timerName('Bake the bread 25 minutes, until golden')).toBe('Bake the bread');
    expect(timerName('Simmer, covered, for 20 minutes.')).toBe('Simmer covered');
    expect(timerName('Let it rest for about 10 minutes')).toBe('Let it rest');
    expect(timerName('20 minutes in the oven', 'Chicken tinga')).toBe('Chicken tinga');
    expect(timerName('Coat salmon; bake at 425°F for 12 minutes.')).toBe('Bake');
    expect(timerName('Sear the steak, then rest for 5 minutes')).toBe('Rest');
  });

  it('finds the ingredients a step uses', () => {
    const lines = ['2 lb chicken thighs, trimmed', '1 onion', 'Sauce:', '2 chipotles in adobo', 'Salt'];
    expect(ingredientsIn('Sear the thighs in batches.', lines)).toEqual(['2 lb chicken thighs, trimmed']);
    expect(ingredientsIn('Blend the chipotles with the onion.', lines)).toEqual(['1 onion', '2 chipotles in adobo']);
    expect(ingredientsIn('Serve warm.', lines)).toEqual([]);
  });
});
