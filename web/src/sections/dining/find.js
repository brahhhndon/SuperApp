/**
 * Finding a restaurant for a night: the Restaurants tab's filters.
 *
 * Every filter lives in the address ("#admin?occasion=casual&cuisine=Thai&day=3"),
 * so a search can be bookmarked, sent, and survives a refresh (CLAUDE.md rule 7).
 * Cuisine families and occasion come from the server (apps/dining/app/services/
 * taste.py); neighborhoods, boroughs, Michelin and how hard a place is to book
 * are read here from the fields each place already has.
 */
import { dayPhrases, matchPhrases, normalize, readPrice } from '../../shared/words.js';

export const OCCASIONS = [
  { id: 'casual', label: 'Casual' },
  { id: 'date', label: 'Date night' },
  { id: 'special', label: 'Special occasion' },
];

export const PRICES = [
  { id: '$', label: '$' },
  { id: '$$', label: '$$' },
  { id: '$$$', label: '$$$' },
  { id: '$$$$', label: '$$$$' },
];

// Sunday = 0, as open_days stores it.
export const DAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'].map((label, i) => ({ id: String(i), label }));
const DAY_NAMES = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'];

export const SORTS = [
  { id: '', label: 'Starred first' },
  { id: 'easy', label: 'Easiest to book' },
  { id: 'price', label: 'Price' },
  { id: 'name', label: 'Name' },
];

const DIFFICULTY = { easy: 0, medium: 1, hard: 2, very_hard: 3 };

// How hard a place is to book, as Notion's Difficulty has it (owner,
// 2026-11-03: "easy to book" was only a sort).
export const BOOKING = [
  { id: 'easy', label: 'Easy' },
  { id: 'medium', label: 'Medium' },
  { id: 'hard', label: 'Hard' },
  { id: 'very_hard', label: 'Very hard' },
];

// Notion's Meals (2026-11-04), in the order of the day. A place
// nobody has checked has none, and still counts as dinner.
export const MEALS = [
  { id: 'breakfast', label: 'Breakfast' },
  { id: 'brunch', label: 'Brunch' },
  { id: 'lunch', label: 'Lunch' },
  { id: 'dinner', label: 'Dinner' },
];

/** Whether a place serves a meal; unknown meals mean dinner, as before the field. */
export function serves(row, meal) {
  if (!Array.isArray(row.meals) || !row.meals.length) return meal === 'dinner';
  return row.meals.includes(meal);
}

export const MICHELIN = [
  { id: 'stars', label: 'Stars' },
  { id: 'bib', label: 'Bib Gourmand' },
  { id: 'recommended', label: 'Recommended' },
];

/**
 * Which Michelin chip a place's Michelin field is under. The field is free
 * text: the owner's places say "*", "**", "Bib Gourmand", "Recommended"; the
 * demo copy says "2 stars". Anything else, or nothing, is under none.
 */
export function michelinKind(text) {
  const said = String(text || '').toLowerCase();
  if (said.includes('bib')) return 'bib';
  if (said.includes('recommend')) return 'recommended';
  if (/[*★]|\bstars?\b/.test(said)) return 'stars';
  return '';
}

export const EMPTY = {
  q: '', occasion: '', cuisine: '', neighborhood: '', price: [], michelin: [], difficulty: [], day: '', meal: '',
  sort: '', closed: false, measure: false, both: false,
};

const listOf = (value, choices) => (value || '').split(',').filter((x) => choices.some((o) => o.id === x));

/** Filters from a hash such as "#admin?occasion=casual&price=$,$$". */
export function readFilters(hash) {
  const query = String(hash || '').split('?')[1] || '';
  const p = new URLSearchParams(query);
  return {
    q: p.get('q') || '',
    occasion: OCCASIONS.some((o) => o.id === p.get('occasion')) ? p.get('occasion') : '',
    cuisine: p.get('cuisine') || '',
    neighborhood: p.get('neighborhood') || '',
    price: listOf(p.get('price'), PRICES),
    michelin: listOf(p.get('michelin'), MICHELIN),
    difficulty: listOf(p.get('difficulty'), BOOKING),
    day: DAYS.some((d) => d.id === p.get('day')) ? p.get('day') : '',
    meal: MEALS.some((m) => m.id === p.get('meal')) ? p.get('meal') : '',
    sort: SORTS.some((s) => s.id === p.get('sort')) ? p.get('sort') : '',
    closed: p.get('closed') === '1',
    measure: p.get('measure') === '1',
    both: p.get('both') === '1',
  };
}

/** Whether an address is the Restaurants list's. */
export const onRestaurants = (hash) => /^#\/?admin(\?|$)/.test(String(hash || ''));

/** The open restaurant's id in an address, or null. */
export function readOpen(hash) {
  const id = new URLSearchParams(String(hash || '').split('?')[1] || '').get('open');
  return onRestaurants(hash) && /^\d+$/.test(id || '') ? Number(id) : null;
}

/** The hash for a set of filters, and the restaurant open over them; "#admin" when there are none. */
export function writeFilters(filters, open = null) {
  const p = new URLSearchParams();
  if (filters.q) p.set('q', filters.q);
  if (filters.occasion) p.set('occasion', filters.occasion);
  if (filters.cuisine) p.set('cuisine', filters.cuisine);
  if (filters.neighborhood) p.set('neighborhood', filters.neighborhood);
  if (filters.price?.length) p.set('price', filters.price.join(','));
  if (filters.michelin?.length) p.set('michelin', filters.michelin.join(','));
  if (filters.difficulty?.length) p.set('difficulty', filters.difficulty.join(','));
  if (filters.day) p.set('day', filters.day);
  if (filters.meal) p.set('meal', filters.meal);
  if (filters.sort) p.set('sort', filters.sort);
  if (filters.closed) p.set('closed', '1');
  if (filters.measure) p.set('measure', '1');
  if (filters.both) p.set('both', '1');
  if (open != null) p.set('open', open);
  const query = p.toString().replace(/%24/g, '$').replace(/%2C/g, ',');
  return query ? `#admin?${query}` : '#admin';
}

/**
 * Whether a place's neighborhood is inside an area: the same name, or one that
 * holds it as whole words ("East Williamsburg" is in Williamsburg, "Midtown
 * (Bryant Park)" in Midtown). "Greenwich Village" is not in "West Village".
 */
export function inNeighborhood(name, area) {
  const said = normalize(area);
  return Boolean(said) && ` ${normalize(name)} `.includes(` ${said} `);
}

/**
 * Whether a place is in an area: a borough chip ("Brooklyn") by the place's
 * borough, a neighborhood chip by inNeighborhood.
 */
export function inArea(row, area) {
  return (Boolean(normalize(area)) && normalize(row.borough) === normalize(area)) || inNeighborhood(row.neighborhood, area);
}

export function matches(row, f) {
  if (row.closed && !f.closed) return false;
  if (f.occasion && row.occasion !== f.occasion) return false;
  if (f.cuisine && !(row.cuisine_families || []).includes(f.cuisine)) return false;
  if (f.neighborhood && !inArea(row, f.neighborhood)) return false;
  if (f.price.length && !f.price.includes(row.price_tier)) return false;
  if (f.michelin?.length && !f.michelin.includes(michelinKind(row.michelin))) return false;
  if (f.difficulty?.length && !f.difficulty.includes(row.difficulty)) return false;
  // Unknown open days count as open: a filter should not hide a place for
  // a field nobody filled in.
  if (f.day && Array.isArray(row.open_days) && row.open_days.length && !row.open_days.includes(Number(f.day))) {
    return false;
  }
  if (f.meal && !serves(row, f.meal)) return false;
  // The Resy places waiting on Measure on Resy (the server's needs_measure).
  if (f.measure && !row.needs_measure) return false;
  // Both of you said Want to go (the server's both_want, 2026-11-14).
  if (f.both && !row.both_want) return false;
  if (f.q) {
    const needle = f.q.trim().toLowerCase();
    const hay = [row.name, row.neighborhood, row.borough, row.cuisine, row.platform_name, row.tip]
      .filter(Boolean).join(' ').toLowerCase();
    if (!hay.includes(needle)) return false;
  }
  return true;
}

const byName = (a, b) => a.name.localeCompare(b.name);

export function sortRows(rows, sort) {
  const out = [...rows];
  if (sort === 'name') return out.sort(byName);
  if (sort === 'price') {
    return out.sort((a, b) => (a.price_tier || '').length - (b.price_tier || '').length || byName(a, b));
  }
  if (sort === 'easy') {
    const level = (r) => DIFFICULTY[r.difficulty] ?? 1.5;
    return out.sort((a, b) => level(a) - level(b) || byName(a, b));
  }
  return out.sort((a, b) => Number(b.starred) - Number(a.starred) || byName(a, b));
}

/**
 * One row of chips for `key`, from what each open place is (`valuesOf`). Each
 * count is how many places the chip would show with the other filters as they
 * are ("Casual" chosen: "Thai 1", not every Thai place), so a chip says what
 * tapping it gives. The order is by how many open places each has overall, so
 * chips don't jump around while you filter (found in the Simulator,
 * 2026-11-01: counts ignored the occasion).
 */
function chipOptions(rows, f, key, valuesOf) {
  const others = { ...f, [key]: '' };
  const total = new Map();
  const here = new Map();
  rows.filter((r) => !r.closed).forEach((r) => {
    const fits = matches(r, others);
    new Set(valuesOf(r)).forEach((value) => {
      total.set(value, (total.get(value) || 0) + 1);
      if (fits) here.set(value, (here.get(value) || 0) + 1);
    });
  });
  return [...total.entries()]
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .map(([id]) => ({ id, label: id, count: here.get(id) || 0 }));
}

/**
 * A fixed row of chips that can be chosen together (Michelin, Booking), each
 * counted the way chipOptions counts: what the chip would add with the other
 * filters as they are.
 */
function choiceOptions(rows, f, key, choices, valueOf) {
  const others = { ...f, [key]: [] };
  const here = new Map();
  rows.filter((r) => !r.closed && matches(r, others)).forEach((r) => {
    const value = valueOf(r);
    here.set(value, (here.get(value) || 0) + 1);
  });
  return choices.map((choice) => ({ ...choice, count: here.get(choice.id) || 0 }));
}

export function michelinOptions(rows, f = EMPTY) {
  return choiceOptions(rows, f, 'michelin', MICHELIN, (r) => michelinKind(r.michelin));
}

export function bookingOptions(rows, f = EMPTY) {
  return choiceOptions(rows, f, 'difficulty', BOOKING, (r) => r.difficulty);
}

/** The four meals, each counted as the other chips are: what tapping it shows. */
export function mealOptions(rows, f = EMPTY) {
  const fits = rows.filter((r) => !r.closed && matches(r, { ...f, meal: '' }));
  return MEALS.map((meal) => ({ ...meal, count: fits.filter((r) => serves(r, meal.id)).length }));
}

/** The cuisine families present, most common first. */
export function cuisineOptions(rows, f = EMPTY) {
  return chipOptions(rows, f, 'cuisine', (r) => r.cuisine_families || []);
}

/**
 * The boroughs, then the neighborhoods, each most common first. A name that
 * holds another as whole words is not a chip of its own but counts under it:
 * The owner's 102 places had "Williamsburg" 9, "East Williamsburg" 1 and "South
 * Williamsburg" 1, and "Italian in Williamsburg" means all eleven. Boroughs
 * lead the row only when the places are in more than one. Each chip's `words`
 * are the names it covers, for search in words.
 */
export function neighborhoodOptions(rows, f = EMPTY) {
  const open = rows.filter((r) => !r.closed);
  const distinct = (field) => [...new Set(open.filter((r) => r[field]?.trim()).map((r) => r[field].trim()))];
  const boroughs = distinct('borough');
  const shown = boroughs.length > 1 ? boroughs : [];
  const isBorough = (name) => shown.some((b) => normalize(b) === normalize(name));
  const names = distinct('neighborhood');
  const areas = names.filter((n) => !isBorough(n) && !names.some((other) => other !== n && inNeighborhood(n, other)));
  const areasOf = (name) => areas.filter((area) => inNeighborhood(name, area));
  const options = chipOptions(rows, f, 'neighborhood', (r) => [
    ...shown.filter((b) => inArea(r, b)), ...(r.neighborhood ? areasOf(r.neighborhood) : []),
  ]).map((option) => ({
    ...option, words: isBorough(option.id) ? [] : names.filter((n) => inNeighborhood(n, option.id)),
  }));
  return [...options.filter((o) => isBorough(o.id)), ...options.filter((o) => !isBorough(o.id))];
}

/**
 * What a saved search keeps: the filters and the order, not "show closed"
 * or "to measure", which are chores rather than searches.
 */
export function savable(f) {
  const { closed: _closed, measure: _measure, ...rest } = f;
  return rest;
}

export function isFiltered(f) {
  return Boolean(f.q || f.occasion || f.cuisine || f.neighborhood || f.price.length || f.michelin?.length
    || f.difficulty?.length || f.day || f.meal || f.measure || f.both);
}

const MEAL_LABEL = Object.fromEntries(MEALS.map((m) => [m.id, m.label]));

const MICHELIN_WORDS = { stars: 'Michelin-starred', bib: 'Bib Gourmand', recommended: 'Michelin Recommended' };

/** "Michelin-starred or Bib Gourmand", in the chips' order; all three is just "Michelin". */
export function michelinWords(michelin) {
  if (MICHELIN.every((m) => michelin?.includes(m.id))) return 'Michelin';
  return MICHELIN.filter((m) => michelin?.includes(m.id)).map((m) => MICHELIN_WORDS[m.id]).join(' or ');
}

/** "easy or medium to book", in the chips' order. */
export function bookingWords(difficulty) {
  const levels = BOOKING.filter((b) => difficulty?.includes(b.id)).map((b) => b.label.toLowerCase());
  return levels.length ? `${levels.join(' or ')} to book` : '';
}

/**
 * "casual Michelin-starred Thai places in Greenpoint open on Wednesday, easy
 * to book", for the count and the empty state.
 */
export function describe(f) {
  const occasion = { casual: 'casual', date: 'date-night', special: 'special-occasion' }[f.occasion] || '';
  const words = [occasion, michelinWords(f.michelin), f.cuisine, f.price.length ? f.price.join(' or ') : '']
    .filter(Boolean);
  let text = `${words.join(' ')}${words.length ? ' ' : ''}places`;
  if (f.neighborhood) text += ` in ${f.neighborhood}`;
  if (f.meal) text += ` for ${f.meal}`;
  if (f.day) text += ` open on ${DAY_NAMES[Number(f.day)]}`;
  if (f.difficulty?.length) text += `, ${bookingWords(f.difficulty)}`;
  if (f.q) text += ` matching “${f.q.trim()}”`;
  if (f.measure) text += ' to measure on Resy';
  if (f.both) text += ' you both want to go to';
  return text;
}

/**
 * Prices in words: "$$", "up to $$$" for a run from the cheapest, "$$ to
 * $$$$" for another run, and "$ or $$$" for tiers that skip one. "$ or $$ or
 * $$$" read badly in the search-in-words line (Nov 2).
 */
export function priceWords(price) {
  if (!price?.length) return '';
  if (price.length === 1) return price[0];
  const tiers = PRICES.map((p) => p.id);
  const at = price.map((p) => tiers.indexOf(p)).sort((a, b) => a - b);
  if (!at.every((n, i) => i === 0 || n === at[i - 1] + 1)) return at.map((n) => tiers[n]).join(' or ');
  const [low, high] = [tiers[at[0]], tiers[at[at.length - 1]]];
  return at[0] === 0 ? `up to ${high}` : `${low} to ${high}`;
}

const NAME_MAX = 40;
const SHORT_DAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];

/**
 * A name to offer when saving a search: "Casual Thai $$ in Greenpoint,
 * Wednesday". Never cut mid-word or mid-filter (it was "…, Frida" in the
 * browser, Nov 2): the day shortens first ("Fri"), then whole filters go, the
 * typed words first, then how hard to book, the price, Michelin, the occasion
 * and the neighborhood. The owner can always type his own.
 */
export function nameFor(f) {
  const parts = {
    occasion: OCCASIONS.find((o) => o.id === f.occasion)?.label || '', michelin: michelinWords(f.michelin),
    cuisine: f.cuisine, meal: f.meal, price: priceWords(f.price),
    q: f.q.trim() ? `“${f.q.trim()}”` : '',
  };
  const say = (keep, days) => {
    const what = ['occasion', 'michelin', 'cuisine', 'meal', 'price', 'q'].filter((k) => keep.includes(k) && parts[k])
      .map((k) => parts[k]).join(' ');
    const where = keep.includes('neighborhood') ? f.neighborhood : '';
    const text = what && where ? `${what} in ${where}` : what || where;
    const name = [text, keep.includes('booking') && bookingWords(f.difficulty), f.day && days[Number(f.day)]]
      .filter(Boolean).join(', ');
    return name.charAt(0).toUpperCase() + name.slice(1);
  };
  let keep = ['occasion', 'michelin', 'cuisine', 'meal', 'price', 'q', 'neighborhood', 'booking'];
  const tries = [say(keep, DAY_NAMES)];
  for (const gone of ['', 'q', 'booking', 'price', 'michelin', 'occasion', 'neighborhood']) {
    keep = keep.filter((k) => k !== gone);
    tries.push(say(keep, SHORT_DAYS));
  }
  return tries.find((name) => name.length <= NAME_MAX) || tries[tries.length - 1].slice(0, NAME_MAX);
}

/** What the folded "More filters" holds: "$$ · Bib Gourmand · Wednesday · Easiest to book". */
export function moreSummary(f) {
  const parts = [];
  if (f.price.length) parts.push(f.price.join(' or '));
  if (f.michelin?.length) parts.push(michelinWords(f.michelin));
  if (f.difficulty?.length) parts.push(bookingWords(f.difficulty));
  if (f.day) parts.push(DAY_NAMES[Number(f.day)]);
  if (f.meal) parts.push(MEAL_LABEL[f.meal]);
  parts.push((SORTS.find((s) => s.id === f.sort) || SORTS[0]).label);
  return parts.join(' · ');
}

export const OCCASION_LABEL = Object.fromEntries(OCCASIONS.map((o) => [o.id, o.label]));

// The words apps/dining/app/services/taste.py reads as each family, so what
// it files as Japanese, "sushi" typed here finds too. apps/dining/tests/test_words.py
// fails if the two lists differ.
export const FAMILY_WORDS = {
  'Italian': ['pasta', 'tuscan', 'emilia', 'romagna', 'roman', 'sicilian', 'neapolitan', 'pizza', 'pizzeria', 'trattoria', 'osteria'],
  'French': ['bistro', 'brasserie', 'parisian', 'provencal'],
  'American': ['farm-to-table', 'farm', 'steakhouse', 'steak', 'burger', 'southern', 'barbecue', 'bbq', 'diner'],
  'Seafood': ['oyster', 'oysters', 'fish', 'raw bar'],
  'Nordic': ['scandinavian', 'danish', 'swedish', 'norwegian'],
  'Mediterranean': ['greek', 'levantine', 'middle eastern', 'israeli', 'lebanese', 'turkish'],
  'Spanish': ['tapas', 'basque', 'catalan'],
  'Caribbean': ['jamaican', 'trinidadian', 'haitian', 'puerto rican', 'cuban'],
  'Chinese': ['cantonese', 'sichuan', 'szechuan', 'shanghainese', 'dim sum', 'hunan', 'dumpling', 'dumplings'],
  'Japanese': ['sushi', 'omakase', 'izakaya', 'ramen', 'kaiseki', 'yakitori', 'udon', 'soba'],
  'Korean': ['kbbq'],
  'Thai': ['isan', 'isaan'],
  'Vietnamese': ['pho', 'banh mi'],
  'Indian': ['south indian', 'punjabi', 'tandoori'],
  'Mexican': ['taqueria', 'tacos', 'oaxacan'],
  'Latin American': ['peruvian', 'argentinian', 'argentine', 'colombian', 'brazilian', 'latin'],
};

const OCCASION_WORDS = {
  casual: ['casual', 'chill', 'low key', 'lowkey', 'laid back', 'relaxed', 'easy', 'weeknight', 'quick bite'],
  date: ['date', 'date night', 'romantic', 'cozy'],
  special: ['special', 'special occasion', 'anniversary', 'birthday', 'celebration', 'celebrate', 'fancy'],
};

const MICHELIN_SAID = {
  stars: ['michelin star', 'michelin stars', 'michelin starred', 'starred michelin', 'one star', 'two star',
    'three star', '1 star', '2 star', '3 star'],
  bib: ['bib', 'bib gourmand'],
  recommended: ['michelin recommended'],
  // "Michelin" alone: anything in the guide.
  any: ['michelin', 'michelin guide', 'in the guide'],
};

// Said for how hard a place is to book. "Easy" alone is casual (OCCASION_WORDS).
const BOOKING_SAID = {
  easy: ['easy to book', 'easy to get', 'easy to get into', 'easy reservation', 'easy reservations'],
};

// Said for a meal. "Dinner" stays out: every place unchecked counts as one.
const MEAL_SAID = {
  breakfast: ['breakfast'], brunch: ['brunch'], lunch: ['lunch'],
};

// Short names New Yorkers say for a neighborhood; each is understood only
// when that neighborhood has a chip.
const NEIGHBORHOOD_WORDS = {
  'Lower East Side': ['les'], 'Upper East Side': ['ues'], 'Upper West Side': ['uws'],
  'Financial District': ['fidi'], 'Meatpacking District': ['meatpacking'],
};

/**
 * "casual Thai in Greenpoint, Wednesday, under $$, easy to book" as filters
 * (shared/words.js): what it sets, the same in words for the confirmation
 * line, and the words it did not know, which stay as search text. `cuisines`
 * and `neighborhoods` are the chips on hand (cuisineOptions,
 * neighborhoodOptions), so only what has a chip can be understood.
 */
export function understand(text, { cuisines = [], neighborhoods = [] } = {}, now = new Date()) {
  const { price, rest: unpriced } = readPrice(text);
  const phrases = [
    ...Object.entries(OCCASION_WORDS).map(([occasion, words]) => ({ occasion, words })),
    ...cuisines.map((c) => ({ cuisine: c.id, words: [c.id, ...(FAMILY_WORDS[c.id] || [])] })),
    ...neighborhoods.map((n) => ({
      neighborhood: n.id, words: [n.id, ...(n.words || []), ...(NEIGHBORHOOD_WORDS[n.id] || [])],
    })),
    ...Object.entries(MICHELIN_SAID).map(([michelin, words]) => ({ michelin, words })),
    ...Object.entries(BOOKING_SAID).map(([difficulty, words]) => ({ difficulty, words })),
    ...Object.entries(MEAL_SAID).map(([meal, words]) => ({ meal, words })),
    ...dayPhrases(now).map(({ day, words }) => ({ day: String(day), words })),
  ];
  const { found, rest } = matchPhrases(unpriced, phrases);
  const set = {};
  for (const hit of found) {
    if (hit.occasion && !set.occasion) set.occasion = hit.occasion;
    if (hit.cuisine && !set.cuisine) set.cuisine = hit.cuisine;
    if (hit.neighborhood && !set.neighborhood) set.neighborhood = hit.neighborhood;
    if (hit.michelin && !set.michelin) set.michelin = hit.michelin === 'any' ? MICHELIN.map((m) => m.id) : [hit.michelin];
    if (hit.difficulty && !set.difficulty) set.difficulty = [hit.difficulty];
    if (hit.day && !set.day) set.day = hit.day;
    if (hit.meal && !set.meal) set.meal = hit.meal;
  }
  if (price) set.price = price;
  const said = [
    set.occasion && OCCASION_LABEL[set.occasion], set.michelin && michelinWords(set.michelin), set.cuisine,
    set.price && priceWords(set.price), set.neighborhood && `in ${set.neighborhood}`,
    set.meal && `for ${set.meal}`, set.day && DAY_NAMES[Number(set.day)], set.difficulty && bookingWords(set.difficulty),
    rest && `“${rest}”`,
  ].filter(Boolean);
  // Something understood, or it is just a search and the search box is enough.
  if (!Object.keys(set).length) return null;
  return { set: { ...set, q: rest }, said };
}
