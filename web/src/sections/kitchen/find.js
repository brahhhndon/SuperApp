/**
 * The Recipes tab's filters as a search: whether any is set, and a name to
 * offer when saving one ("Quick Vegetarian", "Favorite Italian Dinner").
 * The filters themselves are App.jsx's `filters` state.
 */
import { matchPhrases } from '../../shared/words.js';

export const EMPTY_FILTERS = {
  cat: 'All', status: '', cuisine: '', protein: '', equip: '', q: '', sort: 'recent', favOnly: false,
};

/** Some filter is set. An order on its own is not a search worth saving. */
export function isFiltered(f) {
  return Boolean(f.cat !== 'All' || f.status || f.cuisine || f.protein || f.equip || f.q.trim() || f.favOnly);
}

const SORT_WORD = { quick: 'Quick', rating: 'Best-rated', coverage: 'On-hand' };

/** "Quick Vegetarian", "Favorite Italian Dinner", "Want to try Grill". */
export function nameFor(f) {
  const words = [
    SORT_WORD[f.sort], f.favOnly ? 'Favorite' : '', f.status, f.cuisine, f.protein,
    f.cat !== 'All' ? f.cat : '', f.equip, f.q.trim() ? `“${f.q.trim()}”` : '',
  ].filter(Boolean);
  return words.join(' ').slice(0, 40);
}

/** What a saved search keeps: every filter, with the defaults filled back in on the way out. */
export const savable = (f) => ({ ...f });
export const fromSaved = (value) => ({ ...EMPTY_FILTERS, ...value });

const CAT_WORDS = {
  Dinner: ['dinner', 'dinners', 'supper', 'weeknight dinner'], Component: ['component', 'components', 'sauce', 'sauces'],
  Baking: ['baking', 'bake', 'bread'], Dessert: ['dessert', 'desserts', 'sweet', 'sweets'],
  'Meal prep': ['meal prep', 'prep', 'batch'], Side: ['side', 'sides', 'side dish'],
  Breakfast: ['breakfast', 'brunch'], Entertaining: ['entertaining', 'party', 'guests', 'company'],
  Drinks: ['drink', 'drinks', 'cocktail', 'cocktails'],
};
const CUISINE_WORDS = {
  Asian: ['asian', 'thai', 'chinese', 'japanese', 'korean', 'vietnamese', 'stir fry'],
  'Mexican / Southwestern': ['mexican', 'southwestern', 'tex mex', 'tacos'],
  Mediterranean: ['mediterranean', 'greek'], Italian: ['italian', 'pasta'], Indian: ['indian', 'curry'],
  American: ['american'], French: ['french'], 'Middle Eastern': ['middle eastern', 'lebanese'],
};
const PROTEIN_WORDS = {
  Chicken: ['chicken'], Salmon: ['salmon'], Shrimp: ['shrimp', 'prawns'],
  'Other seafood': ['seafood', 'fish', 'scallops', 'cod'], Beef: ['beef', 'steak'], Pork: ['pork'],
  Turkey: ['turkey'], Vegetarian: ['vegetarian', 'veggie', 'meatless', 'vegan'], Tofu: ['tofu'],
};
const EQUIP_WORDS = {
  Grill: ['grill', 'grilled', 'grilling'], Oven: ['oven', 'roasted', 'sheet pan'], Stovetop: ['stovetop', 'one pot'],
  'Air Fryer': ['air fryer', 'airfryer'], 'Sous Vide': ['sous vide'], 'Instant Pot': ['instant pot', 'pressure cooker'],
  'Slow Cooker': ['slow cooker', 'crock pot', 'crockpot'], Mixer: ['mixer'], 'Cast Iron': ['cast iron', 'skillet'],
};
const STATUS_WORDS = {
  'Want to try': ['want to try', 'to try', 'new', 'untried'], 'Make this week': ['this week'],
  'In rotation': ['in rotation', 'rotation', 'regular', 'usual'], Idea: ['idea', 'ideas'],
};
const SORT_WORDS = {
  quick: ['quick', 'quickest', 'fast', 'easy', 'weeknight'], rating: ['best', 'best rated', 'top rated', 'highest rated'],
  coverage: ['on hand', 'what i have', 'use up', 'with what i have'],
};

/**
 * "quick vegetarian dinner" as Recipe Box filters (shared/words.js): what it
 * sets, the same in words, and the rest as search text.
 */
export function understand(text) {
  const groups = [['cat', CAT_WORDS], ['cuisine', CUISINE_WORDS], ['protein', PROTEIN_WORDS],
    ['equip', EQUIP_WORDS], ['status', STATUS_WORDS], ['sort', SORT_WORDS]];
  const phrases = [
    ...groups.flatMap(([field, table]) => Object.entries(table).map(([value, words]) => ({ field, value, words }))),
    { field: 'favOnly', value: true, words: ['favorite', 'favorites', 'fave', 'faves', 'fav', 'loved'] },
  ];
  const { found, rest } = matchPhrases(text, phrases);
  const set = {};
  for (const hit of found) if (!(hit.field in set)) set[hit.field] = hit.value;
  if (!Object.keys(set).length) return null;
  const sortSaid = { quick: 'Quickest first', rating: 'Best rated', coverage: 'Most on hand' };
  const said = [set.favOnly && 'Favorites', set.status, set.cuisine, set.protein, set.cat, set.equip,
    set.sort && sortSaid[set.sort], rest && `“${rest}”`].filter(Boolean);
  return { set: { ...set, q: rest }, said };
}
