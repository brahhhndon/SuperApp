// Regression controls from MIGRATION-PLAN.md §3 for the ingredient matcher.
import { describe, it, expect } from 'vitest';
import { coverLine, partMatches } from '../lib/matcher.js';

describe('matcher — must-NOT-match controls', () => {
  it('"2 cups chicken broth" does not match on-hand chicken thighs', () => {
    expect(partMatches('2 cups chicken broth', ['chicken thighs'])).toBe(false);
  });

  it('"1 can crushed tomatoes" does not match fresh tomatoes', () => {
    expect(partMatches('1 can crushed tomatoes', ['tomatoes'])).toBe(false);
  });

  it('"chipotle peppers in adobo" does not match plain peppers', () => {
    expect(partMatches('chipotle peppers in adobo', ['peppers'])).toBe(false);
  });
});

describe('matcher — must-match controls', () => {
  it('"lemon juice" matches on-hand lemon', () => {
    expect(partMatches('lemon juice', ['lemon'])).toBe(true);
  });

  it('"3 ears sweet corn, husked" matches on-hand sweet corn', () => {
    const result = coverLine('3 ears sweet corn, husked', ['sweet corn'], []);
    expect(result).not.toBeNull();
    expect(result.covered).toBe(true);
    expect(result.usesOnHand).toBe(true);
  });

  it('a tzatziki line is satisfied across pantry staples and on-hand produce', () => {
    const onHand = ['cucumber'];
    const staples = ['Greek yogurt', 'garlic', 'lemon'];
    const result = coverLine('Tzatziki: yogurt, lemon juice, cucumber, garlic', onHand, staples);
    expect(result).not.toBeNull();
    expect(result.covered).toBe(true);
    expect(result.usesOnHand).toBe(true); // cucumber comes from onHand
  });
});

describe('matcher — a trailing cut-shape clause does not block a match', () => {
  it('"1 large eggplant, cut into 1-inch cubes" matches on-hand eggplant', () => {
    const result = coverLine('1 large eggplant, cut into 1-inch cubes', ['eggplant'], []);
    expect(result).not.toBeNull();
    expect(result.covered).toBe(true);
  });

  it('"2 carrots, cut into coins" matches on-hand carrot', () => {
    const result = coverLine('2 carrots, cut into coins', ['carrot'], []);
    expect(result).not.toBeNull();
    expect(result.covered).toBe(true);
  });

  it('"1 potato, cut into quarters" matches on-hand potato', () => {
    const result = coverLine('1 potato, cut into quarters', ['potato'], []);
    expect(result).not.toBeNull();
    expect(result.covered).toBe(true);
  });

  it('"1 zucchini, sliced into discs" matches on-hand zucchini', () => {
    const result = coverLine('1 zucchini, sliced into discs', ['zucchini'], []);
    expect(result).not.toBeNull();
    expect(result.covered).toBe(true);
  });

  it('"1 eggplant, cut into sticks" matches on-hand eggplant', () => {
    const result = coverLine('1 eggplant, cut into sticks', ['eggplant'], []);
    expect(result).not.toBeNull();
    expect(result.covered).toBe(true);
  });

  it('"chicken breasts, cut into cutlets" matches on-hand chicken breasts', () => {
    const result = coverLine('chicken breasts, cut into cutlets', ['chicken breasts'], []);
    expect(result).not.toBeNull();
    expect(result.covered).toBe(true);
  });

  it('"1 pork tenderloin, sliced into medallions" matches on-hand pork tenderloin', () => {
    const result = coverLine('1 pork tenderloin, sliced into medallions', ['pork tenderloin'], []);
    expect(result).not.toBeNull();
    expect(result.covered).toBe(true);
  });

  it('"1 lb chicken breast, cut into tenders" matches on-hand chicken breast', () => {
    const result = coverLine('1 lb chicken breast, cut into tenders', ['chicken breast'], []);
    expect(result).not.toBeNull();
    expect(result.covered).toBe(true);
  });

  it('"1 lb ground beef, formed into patties" matches on-hand ground beef', () => {
    const result = coverLine('1 lb ground beef, formed into patties', ['ground beef'], []);
    expect(result).not.toBeNull();
    expect(result.covered).toBe(true);
  });

  it('"2 carrots, cut into batons" matches on-hand carrot', () => {
    const result = coverLine('2 carrots, cut into batons', ['carrot'], []);
    expect(result).not.toBeNull();
    expect(result.covered).toBe(true);
  });

  it('"fresh basil, cut into chiffonade" matches on-hand basil', () => {
    const result = coverLine('fresh basil, cut into chiffonade', ['basil'], []);
    expect(result).not.toBeNull();
    expect(result.covered).toBe(true);
  });
});

describe('matcher — "steaks" is deliberately not treated as a shape word', () => {
  it('"1 salmon fillet, cut into steaks" does not silently match a differently-cut salmon on hand', () => {
    // Steaks and fillets are genuinely different cuts a shopper cares about — unlike
    // cubes/cutlets/tenders/etc., "steaks" is not safe to treat as pure noise.
    expect(partMatches('cut into steaks', ['salmon'])).toBe(false);
  });
});

describe('matcher — water/ice are never a shopping item', () => {
  it('a water-only line contributes nothing to the shopping gap', () => {
    expect(coverLine('2 cups water', [], [])).toBeNull();
  });

  it('an ice-only line contributes nothing to the shopping gap', () => {
    expect(coverLine('1 cup ice', [], [])).toBeNull();
  });

  it('a spelled-out unit ("1 tablespoon water") still resolves to water-only', () => {
    expect(coverLine('1 tablespoon water', [], [])).toBeNull();
  });

  it('a spelled-out unit ("2 teaspoons cold water") still resolves to water-only', () => {
    expect(coverLine('2 teaspoons cold water', [], [])).toBeNull();
  });
});

describe('matcher — a trailing measurement clause does not block a match', () => {
  it('"boneless, skinless chicken breast, pounded to 1/2-inch thickness" matches on-hand chicken breast', () => {
    const result = coverLine('boneless, skinless chicken breast, pounded to 1/2-inch thickness', ['chicken breast'], []);
    expect(result).not.toBeNull();
    expect(result.covered).toBe(true);
  });

  it('"1 lime, cut to 1/4-inch diameter" matches on-hand lime', () => {
    const result = coverLine('1 lime, cut to 1/4-inch diameter', ['lime'], []);
    expect(result).not.toBeNull();
    expect(result.covered).toBe(true);
  });
});
