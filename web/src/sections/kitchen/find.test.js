import { describe, expect, it } from 'vitest';
import { CATS, CUISINES, EQUIPMENT, PROTEINS, STATUSES } from './constants.js';
import { EMPTY_FILTERS, fromSaved, isFiltered, nameFor, understand } from './find.js';

describe('understand: search in words', () => {
  it('reads "quick vegetarian dinner"', () => {
    expect(understand('quick vegetarian dinner')).toEqual({
      set: { sort: 'quick', protein: 'Vegetarian', cat: 'Dinner', q: '' },
      said: ['Vegetarian', 'Dinner', 'Quickest first'],
    });
  });

  it('reads favorites, a cuisine by a dish, and equipment', () => {
    expect(understand('my favorite thai chicken in the air fryer').set)
      .toEqual({ favOnly: true, cuisine: 'Asian', protein: 'Chicken', equip: 'Air Fryer', q: '' });
  });

  it('keeps the words it does not know as the search', () => {
    expect(understand('salmon with miso').set).toEqual({ protein: 'Salmon', q: 'miso' });
  });

  it('understands nothing in a recipe’s own name', () => {
    expect(understand('Marcella’s tomato sauce')).toEqual({ set: { cat: 'Component', q: 'marcellas tomato' },
      said: ['Component', '“marcellas tomato”'] });
    expect(understand('shakshuka')).toBeNull();
  });

  it('only ever sets values the filters offer', () => {
    const words = 'dinner component baking dessert meal prep side breakfast entertaining drinks asian mexican '
      + 'mediterranean italian indian american french middle eastern chicken salmon shrimp seafood beef pork '
      + 'turkey vegetarian tofu grill oven stovetop air fryer sous vide instant pot slow cooker mixer cast iron '
      + 'want to try this week in rotation idea';
    for (const word of words.split(' ')) {
      const heard = understand(word);
      if (!heard) continue;
      const { set } = heard;
      if (set.cat) expect(CATS).toContain(set.cat);
      if (set.cuisine) expect(CUISINES).toContain(set.cuisine);
      if (set.protein) expect(PROTEINS).toContain(set.protein);
      if (set.equip) expect(EQUIPMENT).toContain(set.equip);
      if (set.status) expect(STATUSES).toContain(set.status);
    }
  });
});

describe('saving a search', () => {
  it('is worth saving with a filter, not with an order alone', () => {
    expect(isFiltered(EMPTY_FILTERS)).toBe(false);
    expect(isFiltered({ ...EMPTY_FILTERS, sort: 'quick' })).toBe(false);
    expect(isFiltered({ ...EMPTY_FILTERS, protein: 'Vegetarian' })).toBe(true);
  });

  it('offers a name and fills the defaults back in', () => {
    expect(nameFor({ ...EMPTY_FILTERS, sort: 'quick', protein: 'Vegetarian' })).toBe('Quick Vegetarian');
    expect(fromSaved({ protein: 'Beef' })).toEqual({ ...EMPTY_FILTERS, protein: 'Beef' });
  });
});
