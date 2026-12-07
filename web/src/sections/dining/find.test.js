/**
 * Finding a restaurant for a night: "a casual Thai place open Wednesday".
 */
import { describe, expect, it } from 'vitest';
import {
  EMPTY, bookingOptions, cuisineOptions, describe as say, inNeighborhood, isFiltered, matches, michelinKind,
  michelinOptions, moreSummary, nameFor, neighborhoodOptions, priceWords, readFilters, savable, sortRows, understand,
  writeFilters,
} from './find.js';

const R = (over) => ({
  id: 1, name: 'X', neighborhood: 'West Village', borough: 'Manhattan', cuisine: 'Italian', price_tier: '$$$',
  difficulty: 'hard', starred: false, closed: false, open_days: [2, 3, 4, 5, 6], occasion: 'date',
  cuisine_families: ['Italian'], ...over,
});

const ROWS = [
  R({ id: 1, name: 'Via Carota', cuisine_families: ['Italian'], occasion: 'date', difficulty: 'very_hard', starred: true }),
  R({ id: 2, name: 'Wayla', cuisine: 'Thai', cuisine_families: ['Thai'], price_tier: '$$', occasion: 'casual',
    difficulty: 'easy', open_days: [0, 1, 2, 3, 4, 5, 6] }),
  R({ id: 3, name: 'Fish Cheeks', cuisine: 'Thai Seafood', cuisine_families: ['Seafood', 'Thai'], price_tier: '$$',
    occasion: 'casual', difficulty: 'medium', open_days: [4, 5, 6] }),
  R({ id: 4, name: 'Le Bernardin', cuisine_families: ['French', 'Seafood'], price_tier: '$$$$', occasion: 'special' }),
  R({ id: 5, name: 'Closed Place', cuisine_families: ['Thai'], occasion: 'casual', closed: true }),
];

const find = (f) => sortRows(ROWS.filter((r) => matches(r, { ...EMPTY, ...f })), f.sort || '').map((r) => r.name);

describe('finding a place', () => {
  it('a casual Thai place open on Wednesday', () => {
    expect(find({ occasion: 'casual', cuisine: 'Thai', day: '3' })).toEqual(['Wayla']);
  });

  it('a place in two families is found under both', () => {
    expect(find({ cuisine: 'Seafood' })).toEqual(['Fish Cheeks', 'Le Bernardin']);
  });

  it('several prices at once', () => {
    expect(find({ price: ['$$', '$$$$'] })).toEqual(['Fish Cheeks', 'Le Bernardin', 'Wayla']);
  });

  it('closed places stay out until asked for', () => {
    expect(find({ cuisine: 'Thai' })).toEqual(['Fish Cheeks', 'Wayla']);
    expect(find({ cuisine: 'Thai', closed: true })).toContain('Closed Place');
  });

  it('unknown open days do not hide a place', () => {
    expect(matches(R({ open_days: null }), { ...EMPTY, day: '1' })).toBe(true);
    expect(matches(R({ open_days: [] }), { ...EMPTY, day: '1' })).toBe(true);
    expect(matches(R({ open_days: [2, 3] }), { ...EMPTY, day: '1' })).toBe(false);
  });

  it('searches words a person would type', () => {
    expect(find({ q: 'west village' }).length).toBe(4);
    expect(find({ q: 'bernardin' })).toEqual(['Le Bernardin']);
  });

  it('sorts starred first by default, or easiest to book', () => {
    expect(find({})[0]).toBe('Via Carota');
    expect(find({ sort: 'easy' })).toEqual(['Wayla', 'Fish Cheeks', 'Le Bernardin', 'Via Carota']);
  });
});

describe('the address', () => {
  it('round-trips every filter, readably', () => {
    const f = {
      ...EMPTY, occasion: 'casual', cuisine: 'Thai', neighborhood: 'West Village', price: ['$', '$$'], day: '3', sort: 'easy',
    };
    const hash = writeFilters(f);
    expect(hash).toBe('#admin?occasion=casual&cuisine=Thai&neighborhood=West+Village&price=$,$$&day=3&sort=easy');
    expect(readFilters(hash)).toEqual(f);
  });

  it('round-trips Michelin and booking, several at once', () => {
    const f = { ...EMPTY, neighborhood: 'Brooklyn', michelin: ['stars', 'bib'], difficulty: ['easy', 'very_hard'] };
    const hash = writeFilters(f);
    expect(hash).toBe('#admin?neighborhood=Brooklyn&michelin=stars,bib&difficulty=easy,very_hard');
    expect(readFilters(hash)).toEqual(f);
    expect(readFilters('#admin?michelin=green,bib&difficulty=impossible')).toEqual({ ...EMPTY, michelin: ['bib'] });
  });

  it('nothing set is plain #admin, and junk is ignored', () => {
    expect(writeFilters(EMPTY)).toBe('#admin');
    expect(readFilters('#admin?occasion=fancy&day=9&price=$$$$$,$')).toEqual({ ...EMPTY, price: ['$'] });
    expect(readFilters('#admin?discovery=4')).toEqual(EMPTY);
  });
});

describe('words', () => {
  it('says what was asked for', () => {
    expect(say({ ...EMPTY, occasion: 'casual', cuisine: 'Thai', day: '3' })).toBe('casual Thai places open on Wednesday');
    expect(isFiltered({ ...EMPTY, sort: 'easy' })).toBe(false);
  });

  it('cuisine options count open places, most common first', () => {
    expect(cuisineOptions(ROWS).slice(0, 2)).toEqual([
      { id: 'Seafood', label: 'Seafood', count: 2 }, { id: 'Thai', label: 'Thai', count: 2 }]);
  });

  it('each count is what tapping the chip would show, given the other filters', () => {
    const casual = cuisineOptions(ROWS, { ...EMPTY, occasion: 'casual' });
    const expected = (family) => ROWS.filter((r) => !r.closed && r.occasion === 'casual'
      && (r.cuisine_families || []).includes(family)).length;
    for (const option of casual) expect(option.count).toBe(expected(option.id));
    // The order stays the overall one, so chips don't move while you filter.
    expect(casual.map((o) => o.id)).toEqual(cuisineOptions(ROWS).map((o) => o.id));
    // The chosen cuisine itself doesn't narrow its own count.
    expect(cuisineOptions(ROWS, { ...EMPTY, cuisine: 'Thai' })).toEqual(cuisineOptions(ROWS));
  });
});

describe('neighborhoods', () => {
  const PLACES = [
    R({ id: 11, name: 'Lilia', neighborhood: 'Williamsburg', occasion: 'date' }),
    R({ id: 12, name: 'Laser Wolf', neighborhood: 'Williamsburg', cuisine_families: ['Mediterranean'] }),
    R({ id: 13, name: 'Win Son', neighborhood: 'East Williamsburg', occasion: 'casual', cuisine_families: ['Chinese'] }),
    R({ id: 14, name: 'Sunday in Brooklyn', neighborhood: 'South Williamsburg', occasion: 'casual' }),
    R({ id: 15, name: 'Le Crocodile', neighborhood: 'Greenpoint', occasion: 'casual', cuisine_families: ['French'] }),
    R({ id: 16, name: 'Via Carota', neighborhood: 'West Village' }),
    R({ id: 17, name: 'Babbo', neighborhood: 'Greenwich Village' }),
    R({ id: 18, name: 'Gone', neighborhood: 'Greenpoint', closed: true }),
    R({ id: 19, name: 'Nowhere', neighborhood: null }),
  ];
  const pick = (f) => PLACES.filter((r) => matches(r, { ...EMPTY, ...f })).map((r) => r.name);

  it('Italian in Williamsburg takes in East and South Williamsburg', () => {
    expect(pick({ cuisine: 'Italian', neighborhood: 'Williamsburg' })).toEqual(['Lilia', 'Sunday in Brooklyn']);
    expect(pick({ occasion: 'casual', neighborhood: 'Greenpoint' })).toEqual(['Le Crocodile']);
  });

  it('a name inside another only on whole words', () => {
    expect(inNeighborhood('Midtown (Bryant Park)', 'Midtown')).toBe(true);
    expect(inNeighborhood('Greenwich Village', 'West Village')).toBe(false);
    expect(inNeighborhood('Greenpoint', 'Green')).toBe(false);
    expect(inNeighborhood(null, 'Greenpoint')).toBe(false);
  });

  it('one chip per area, most places first, counting what it covers', () => {
    const options = neighborhoodOptions(PLACES);
    expect(options.map((o) => [o.id, o.count])).toEqual([
      ['Williamsburg', 4], ['Greenpoint', 1], ['Greenwich Village', 1], ['West Village', 1]]);
    expect(options[0].words).toEqual(['Williamsburg', 'East Williamsburg', 'South Williamsburg']);
  });

  it('each count is what tapping it would show, and the order holds while filtering', () => {
    const casual = neighborhoodOptions(PLACES, { ...EMPTY, occasion: 'casual' });
    expect(casual.map((o) => [o.id, o.count])).toEqual([
      ['Williamsburg', 2], ['Greenpoint', 1], ['Greenwich Village', 0], ['West Village', 0]]);
    expect(neighborhoodOptions(PLACES, { ...EMPTY, neighborhood: 'Greenpoint' })).toEqual(neighborhoodOptions(PLACES));
  });

  it('is said, saved and named', () => {
    const f = { ...EMPTY, occasion: 'casual', cuisine: 'Italian', neighborhood: 'Williamsburg' };
    expect(say(f)).toBe('casual Italian places in Williamsburg');
    expect(isFiltered({ ...EMPTY, neighborhood: 'Greenpoint' })).toBe(true);
    expect(nameFor({ ...f, day: '3' })).toBe('Casual Italian in Williamsburg, Wed');
    expect(nameFor({ ...EMPTY, cuisine: 'Thai', neighborhood: 'Greenpoint', day: '3' })).toBe('Thai in Greenpoint, Wednesday');
    expect(nameFor({ ...EMPTY, neighborhood: 'Greenpoint' })).toBe('Greenpoint');
    expect(nameFor({ ...EMPTY, occasion: 'special', cuisine: 'Latin American', neighborhood: 'Lower East Side', day: '5' }))
      .toBe('Latin American in Lower East Side, Fri');
  });
});

describe('boroughs, Michelin and booking', () => {
  // The owner's places say Michelin as "*" to "***", "Bib Gourmand" and
  // "Recommended"; the demo copy says "2 stars".
  const PLACES = [
    R({ id: 21, name: 'Lilia', neighborhood: 'Williamsburg', borough: 'Brooklyn', michelin: 'Recommended', difficulty: 'very_hard' }),
    R({ id: 22, name: 'Win Son', neighborhood: 'East Williamsburg', borough: 'Brooklyn', michelin: 'Bib Gourmand', difficulty: 'easy' }),
    R({ id: 23, name: 'Le Crocodile', neighborhood: 'Greenpoint', borough: 'Brooklyn', michelin: null, difficulty: 'easy' }),
    R({ id: 24, name: 'Atomix', neighborhood: 'NoMad', borough: 'Manhattan', michelin: '**', difficulty: 'very_hard' }),
    R({ id: 25, name: 'Le Bernardin', neighborhood: 'Midtown', borough: 'Manhattan', michelin: '3 stars', difficulty: 'medium' }),
    R({ id: 26, name: 'Via Carota', neighborhood: 'West Village', borough: 'Manhattan', michelin: '', difficulty: 'hard' }),
    R({ id: 27, name: 'Rolo’s', neighborhood: 'Ridgewood', borough: 'Queens', difficulty: 'easy' }),
    R({ id: 28, name: 'Gone', neighborhood: 'Greenpoint', borough: 'Brooklyn', michelin: '*', closed: true }),
  ];
  const pick = (f) => PLACES.filter((r) => matches(r, { ...EMPTY, ...f })).map((r) => r.name);

  it('reads every way the Michelin field is written', () => {
    expect(['*', '***', '★★', '1 star', '2 stars', 'Bib Gourmand', 'bib', 'Recommended', '', null]
      .map(michelinKind)).toEqual(['stars', 'stars', 'stars', 'stars', 'stars', 'bib', 'bib', 'recommended', '', '']);
  });

  it('a borough leads the neighborhood row and holds all of its places', () => {
    const options = neighborhoodOptions(PLACES);
    expect(options.slice(0, 3).map((o) => [o.id, o.count])).toEqual([['Brooklyn', 3], ['Manhattan', 3], ['Queens', 1]]);
    expect(options[3]).toMatchObject({ id: 'Williamsburg', count: 2 });
    expect(pick({ neighborhood: 'Brooklyn' })).toEqual(['Lilia', 'Win Son', 'Le Crocodile']);
    expect(pick({ neighborhood: 'Brooklyn', difficulty: ['easy'] })).toEqual(['Win Son', 'Le Crocodile']);
  });

  it('no borough chips when every place is in one', () => {
    const manhattan = PLACES.filter((r) => r.borough === 'Manhattan');
    expect(neighborhoodOptions(manhattan).map((o) => o.id)).toEqual(['Midtown', 'NoMad', 'West Village']);
  });

  it('Michelin and booking choices add up, and count what tapping would show', () => {
    expect(pick({ michelin: ['stars'] })).toEqual(['Atomix', 'Le Bernardin']);
    expect(pick({ michelin: ['stars', 'bib'] })).toEqual(['Win Son', 'Atomix', 'Le Bernardin']);
    expect(pick({ difficulty: ['easy', 'medium'] })).toEqual(['Win Son', 'Le Crocodile', 'Le Bernardin', 'Rolo’s']);
    expect(michelinOptions(PLACES).map((o) => [o.id, o.count])).toEqual([['stars', 2], ['bib', 1], ['recommended', 1]]);
    expect(michelinOptions(PLACES, { ...EMPTY, neighborhood: 'Brooklyn' }).map((o) => o.count)).toEqual([0, 1, 1]);
    expect(bookingOptions(PLACES, { ...EMPTY, neighborhood: 'Brooklyn' }).map((o) => [o.id, o.count]))
      .toEqual([['easy', 2], ['medium', 0], ['hard', 0], ['very_hard', 1]]);
    // Its own choice doesn't narrow its own counts.
    expect(bookingOptions(PLACES, { ...EMPTY, difficulty: ['easy'] })).toEqual(bookingOptions(PLACES));
  });

  it('is said, saved and named', () => {
    const f = { ...EMPTY, michelin: ['bib'], neighborhood: 'Brooklyn', difficulty: ['easy'] };
    expect(say(f)).toBe('Bib Gourmand places in Brooklyn, easy to book');
    expect(say({ ...EMPTY, michelin: ['stars', 'bib', 'recommended'], cuisine: 'Italian' })).toBe('Michelin Italian places');
    expect(isFiltered({ ...EMPTY, michelin: ['stars'] })).toBe(true);
    expect(isFiltered({ ...EMPTY, difficulty: ['easy'] })).toBe(true);
    expect(nameFor(f)).toBe('Bib Gourmand in Brooklyn, easy to book');
    expect(nameFor({ ...EMPTY, difficulty: ['easy'], day: '5' })).toBe('Easy to book, Friday');
    // Too long: how hard to book goes, then Michelin.
    expect(nameFor({ ...f, occasion: 'casual', cuisine: 'Italian', day: '3' })).toBe('Casual Italian in Brooklyn, Wed');
  });
});

describe('the folded filters', () => {
  it('say what they hold while folded', () => {
    expect(moreSummary(EMPTY)).toBe('Starred first');
    expect(moreSummary({ ...EMPTY, price: ['$$'], day: '3', sort: 'easy' })).toBe('$$ · Wednesday · Easiest to book');
    expect(moreSummary({ ...EMPTY, michelin: ['stars'], difficulty: ['easy', 'medium'] }))
      .toBe('Michelin-starred · easy or medium to book · Starred first');
  });
});

describe('understand: search in words', () => {
  const chips = {
    cuisines: [{ id: 'Thai' }, { id: 'Japanese' }, { id: 'Italian' }],
    neighborhoods: [
      { id: 'Williamsburg', words: ['Williamsburg', 'East Williamsburg'] }, { id: 'Greenpoint' },
      { id: 'West Village' }, { id: 'Lower East Side' },
    ],
  };
  const cuisines = { cuisines: chips.cuisines };
  const wednesday = new Date(2026, 10, 4);

  it('reads the example from the idea: casual Thai, Wednesday, under $$', () => {
    expect(understand('casual Thai, Wednesday, under $$', cuisines, wednesday)).toEqual({
      set: { occasion: 'casual', cuisine: 'Thai', day: '3', price: ['$', '$$'], q: '' },
      said: ['Casual', 'Thai', 'up to $$', 'Wednesday'],
    });
  });

  it('reads a dish as its cuisine with the server’s words', () => {
    expect(understand('sushi for an anniversary', cuisines, wednesday).set)
      .toEqual({ cuisine: 'Japanese', occasion: 'special', q: '' });
  });

  it('reads tonight as today and keeps unknown words as search text', () => {
    const heard = understand('romantic Italian tonight in the West Village', cuisines, wednesday);
    expect(heard.set).toEqual({ occasion: 'date', cuisine: 'Italian', day: '3', q: 'west village' });
    expect(heard.said.at(-1)).toBe('“west village”');
  });

  it('reads a neighborhood that has a chip', () => {
    expect(understand('casual in Greenpoint', chips, wednesday)).toEqual({
      set: { occasion: 'casual', neighborhood: 'Greenpoint', q: '' }, said: ['Casual', 'in Greenpoint'],
    });
    expect(understand('Italian in Williamsburg', chips, wednesday).set)
      .toEqual({ cuisine: 'Italian', neighborhood: 'Williamsburg', q: '' });
    expect(understand('romantic Italian tonight in the West Village', chips, wednesday).set)
      .toEqual({ occasion: 'date', cuisine: 'Italian', day: '3', neighborhood: 'West Village', q: '' });
  });

  it('reads a name a chip covers, and the short names', () => {
    expect(understand('thai in east williamsburg', chips, wednesday).set)
      .toEqual({ cuisine: 'Thai', neighborhood: 'Williamsburg', q: '' });
    expect(understand('sushi on the LES', chips, wednesday).set)
      .toEqual({ cuisine: 'Japanese', neighborhood: 'Lower East Side', q: '' });
  });

  it('reads Michelin and easy to book', () => {
    expect(understand('michelin star italian', chips).set).toMatchObject({ michelin: ['stars'], cuisine: 'Italian', q: '' });
    expect(understand('bib gourmand in greenpoint', chips).said).toEqual(['Bib Gourmand', 'in Greenpoint']);
    expect(understand('michelin', chips).set.michelin).toEqual(['stars', 'bib', 'recommended']);
    // "easy" alone is casual; "easy to book" is how hard it is to get in.
    expect(understand('easy to book thai', chips).set).toMatchObject({ difficulty: ['easy'], cuisine: 'Thai' });
    expect(understand('easy to book thai', chips).set.occasion).toBeUndefined();
    expect(understand('easy thai', chips).set).toMatchObject({ occasion: 'casual', cuisine: 'Thai' });
  });

  it('understands nothing in a plain search, so the box stays a search', () => {
    expect(understand('Lilia', cuisines, wednesday)).toBeNull();
    expect(understand('', cuisines, wednesday)).toBeNull();
  });

  it('only understands a cuisine that has a chip', () => {
    expect(understand('Korean', cuisines, wednesday)).toBeNull();
  });
});

describe('saving a search', () => {
  it('keeps everything but "show closed"', () => {
    const kept = savable({ ...EMPTY, cuisine: 'Thai', closed: true });
    expect(kept.cuisine).toBe('Thai');
    expect('closed' in kept).toBe(false);
  });

  it('offers a short name', () => {
    expect(nameFor({ ...EMPTY, occasion: 'casual', cuisine: 'Thai', price: ['$$'], day: '3' })).toBe('Casual Thai $$, Wednesday');
    expect(nameFor({ ...EMPTY, day: '5' })).toBe('Friday');
  });

  it('never cuts a name mid-word: the day shortens, then whole filters go', () => {
    const f = { ...EMPTY, occasion: 'date', cuisine: 'Italian', price: ['$', '$$', '$$$'], day: '5' };
    expect(nameFor(f)).toBe('Date night Italian up to $$$, Friday');
    expect(nameFor({ ...f, q: 'west village garden' })).toBe('Date night Italian up to $$$, Fri');
    expect(nameFor({ ...f, occasion: 'special', cuisine: 'Latin American', q: 'rooftop' }))
      .toBe('Special occasion Latin American, Fri');
  });

  it('says prices as a range', () => {
    expect(priceWords(['$', '$$', '$$$'])).toBe('up to $$$');
    expect(priceWords(['$$$', '$$'])).toBe('$$ to $$$');
    expect(priceWords(['$', '$$$'])).toBe('$ or $$$');
    expect(priceWords([])).toBe('');
  });
});

describe('meals and the places to measure (2026-11-04)', () => {
  const DAYTIME = R({ id: 6, name: 'Ramen by Ra', meals: ['breakfast', 'lunch'] });
  const BRUNCH = R({ id: 7, name: 'Buvette', meals: ['brunch', 'lunch', 'dinner'] });
  const UNCHECKED = R({ id: 8, name: 'Unchecked', meals: null, needs_measure: true });
  const rows = [DAYTIME, BRUNCH, UNCHECKED];
  const only = (f) => rows.filter((r) => matches(r, { ...EMPTY, ...f })).map((r) => r.name);

  it('a meal shows the places that serve it; unchecked places count as dinner', () => {
    expect(only({ meal: 'brunch' })).toEqual(['Buvette']);
    expect(only({ meal: 'lunch' })).toEqual(['Ramen by Ra', 'Buvette']);
    expect(only({ meal: 'dinner' })).toEqual(['Buvette', 'Unchecked']);
  });

  it('counts each meal the way the other chips count', async () => {
    const { mealOptions } = await import('./find.js');
    expect(mealOptions(rows).map((m) => [m.id, m.count])).toEqual([
      ['breakfast', 1], ['brunch', 1], ['lunch', 2], ['dinner', 2],
    ]);
  });

  it('"to measure" keeps only the places waiting on Measure on Resy', () => {
    expect(only({ measure: true })).toEqual(['Unchecked']);
  });

  it('both live in the address, and a saved search keeps the meal but not the chore', () => {
    const hash = writeFilters({ ...EMPTY, meal: 'brunch', measure: true });
    expect(hash).toBe('#admin?meal=brunch&measure=1');
    expect(readFilters(hash)).toMatchObject({ meal: 'brunch', measure: true });
    expect(readFilters('#admin?meal=supper').meal).toBe('');
    expect(savable({ ...EMPTY, meal: 'brunch', measure: true })).toMatchObject({ meal: 'brunch' });
    expect(savable({ ...EMPTY, measure: true })).not.toHaveProperty('measure');
    expect(isFiltered({ ...EMPTY, measure: true })).toBe(true);
  });

  it('says them in words', () => {
    expect(say({ ...EMPTY, meal: 'brunch', neighborhood: 'SoHo' })).toBe('places in SoHo for brunch');
    expect(say({ ...EMPTY, measure: true })).toBe('places to measure on Resy');
    expect(moreSummary({ ...EMPTY, meal: 'lunch' })).toBe('Lunch · Starred first');
    expect(nameFor({ ...EMPTY, meal: 'brunch', neighborhood: 'SoHo' })).toBe('Brunch in SoHo');
  });

  it('"brunch" typed in the search is understood as the meal', () => {
    const heard = understand('brunch in SoHo', { neighborhoods: [{ id: 'SoHo' }] });
    expect(heard.set).toMatchObject({ meal: 'brunch', neighborhood: 'SoHo', q: '' });
    expect(heard.said).toContain('for brunch');
  });
});

describe('both want to go (2026-11-14)', () => {
  it('keeps only the places both said Want to go, and round-trips in the hash', () => {
    const f = { ...EMPTY, both: true };
    expect(matches(R({ both_want: true }), f)).toBe(true);
    expect(matches(R({ both_want: false }), f)).toBe(false);
    expect(isFiltered(f)).toBe(true);
    expect(readFilters(writeFilters(f)).both).toBe(true);
    expect(say(f)).toBe('places you both want to go to');
  });
});
