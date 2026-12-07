/**
 * NYC Today's filters as a search the owner can save ("Free this weekend",
 * "Williamsburg music tonight").
 *
 * A saved search keeps the day as a word, not a date: "this weekend" saved on
 * a Tuesday means the coming weekend whenever it is tapped, and a search saved
 * while looking at some other day keeps no day at all.
 */
import { CATEGORIES, TIMES_OF_DAY } from './constants.js';
import { addDays, todayIso, weekendStart } from './lib.js';
import { matchPhrases, normalize } from '../../shared/words.js';

const SETS = ['categories', 'neighborhoods', 'zips', 'times'];
const FLAGS = ['freeOnly', 'paidOnly', 'outdoorOnly', 'indoorOnly'];

/** 'today' | 'tomorrow' | 'weekend' | '' for the day on screen. */
export function whenOf(state, today = todayIso()) {
  if (state.isWeekend) return 'weekend';
  if (state.date === today) return 'today';
  if (state.date === addDays(today, 1)) return 'tomorrow';
  return '';
}

/** The day on screen and the filters, as plain JSON. */
export function savable(state, today = todayIso()) {
  const out = { when: whenOf(state, today), borough: state.borough, query: state.query.trim() };
  for (const key of SETS) out[key] = [...state[key]].sort();
  for (const key of FLAGS) out[key] = Boolean(state[key]);
  return out;
}

/** The state a saved search sets, from the state on screen. */
export function fromSaved(value, state, today = todayIso()) {
  const next = { ...state, query: value.query || '' };
  for (const key of SETS) next[key] = new Set(Array.isArray(value[key]) ? value[key] : []);
  for (const key of FLAGS) next[key] = Boolean(value[key]);
  if (value.borough) next.borough = value.borough;
  if (value.when === 'weekend') Object.assign(next, { date: weekendStart(today), isWeekend: true });
  else if (value.when === 'tomorrow') Object.assign(next, { date: addDays(today, 1), isWeekend: false });
  else if (value.when === 'today') Object.assign(next, { date: today, isWeekend: false });
  return next;
}

/** Some filter is set, or the weekend: "this weekend" alone is worth a chip. */
export function isSearch(state) {
  return Boolean(state.isWeekend || state.query.trim() || SETS.some((k) => state[k].size) || FLAGS.some((k) => state[k]));
}

const WHEN = { weekend: 'this weekend', today: 'today', tomorrow: 'tomorrow' };

/** "Free music, Williamsburg, this weekend". */
export function nameFor(state, neighborhoods = [], today = todayIso()) {
  const what = [
    state.freeOnly ? 'Free' : '', state.paidOnly ? 'Paid' : '', state.outdoorOnly ? 'Outdoor' : '',
    state.indoorOnly ? 'Indoor' : '',
    ...CATEGORIES.filter((c) => state.categories.has(c.value)).map((c) => c.label.toLowerCase()),
    ...TIMES_OF_DAY.filter((t) => state.times.has(t.value)).map((t) => t.label.toLowerCase()),
    state.query.trim() ? `“${state.query.trim()}”` : '',
  ].filter(Boolean).join(' ');
  const where = neighborhoods.filter((n) => state.neighborhoods.has(n.key)).map((n) => n.label).join(' or ');
  const when = WHEN[whenOf(state, today)] || '';
  const text = [what && what[0].toUpperCase() + what.slice(1), where, when].filter(Boolean).join(', ');
  return (text ? text[0].toUpperCase() + text.slice(1) : '').slice(0, 40);
}

const CATEGORY_WORDS = {
  Music: ['music', 'concert', 'concerts', 'live music', 'jazz', 'band', 'bands', 'dj', 'gig'],
  Food: ['food', 'eats', 'tasting', 'dinner', 'brunch'], Meetup: ['meetup', 'meetups', 'networking'],
  Arts: ['art', 'arts', 'gallery', 'galleries', 'museum', 'theater', 'theatre', 'film', 'movie'],
  Outdoor: ['outdoor', 'park', 'parks', 'hike'], Market: ['market', 'markets', 'flea', 'fair', 'pop up'],
  Comedy: ['comedy', 'standup', 'stand up', 'improv'], Sports: ['sports', 'game', 'games', 'run', 'race'],
  Community: ['community', 'volunteer', 'volunteering'],
};
const FLAG_WORDS = {
  freeOnly: ['free', 'no cost'], paidOnly: ['paid', 'ticketed'],
  outdoorOnly: ['outdoors', 'outside', 'open air'], indoorOnly: ['indoors', 'inside', 'indoor'],
};
const TIME_WORDS = {
  Morning: ['morning', 'mornings'], Afternoon: ['afternoon', 'afternoons'],
  Evening: ['evening', 'evenings', 'night'],
};
// Said as a day, but they mean the evening too.
const EVENING_DAYS = ['tonight', 'tomorrow night'];
const WHEN_WORDS = {
  today: ['today', 'tonight'], tomorrow: ['tomorrow', 'tomorrow night'], weekend: ['weekend', 'this weekend'],
};
const FLAG_SAID = { freeOnly: 'Free', paidOnly: 'Paid', outdoorOnly: 'Outdoors', indoorOnly: 'Indoors' };

/**
 * "free music this weekend in Williamsburg" as NYC Today's filters
 * (shared/words.js). `neighborhoods` and `boroughs` are the registry's, so only
 * a place with a chip can be understood. Returns { set, said } or null; `set`
 * goes to applyHeard.
 */
export function understand(text, { neighborhoods = [], boroughs = [] } = {}) {
  const table = (field, words) => Object.entries(words).map(([value, w]) => ({ field, value, words: w }));
  const phrases = [
    ...table('when', WHEN_WORDS), ...table('categories', CATEGORY_WORDS), ...table('flags', FLAG_WORDS),
    ...table('times', TIME_WORDS),
    ...neighborhoods.map((n) => ({ field: 'neighborhoods', value: n.key, label: n.label, words: [n.label] })),
    ...boroughs.map((b) => ({ field: 'borough', value: b.key, label: b.label, words: [b.label] })),
  ];
  const { found, rest } = matchPhrases(text, phrases);
  if (!found.length) return null;
  const set = { categories: [], flags: [], times: [], neighborhoods: [], query: rest };
  const line = ` ${normalize(text)} `;
  if (EVENING_DAYS.some((w) => line.includes(` ${w} `))) set.times.push('Evening');
  const said = [];
  for (const hit of found) {
    if (hit.field === 'when' || hit.field === 'borough') {
      if (!set[hit.field]) set[hit.field] = hit.value;
    } else if (!set[hit.field].includes(hit.value)) {
      set[hit.field].push(hit.value);
    }
  }
  // "free" and "paid" in one breath cancel out; so do indoors and outdoors.
  if (set.flags.includes('freeOnly') && set.flags.includes('paidOnly')) set.flags = set.flags.filter((f) => !['freeOnly', 'paidOnly'].includes(f));
  if (set.flags.includes('outdoorOnly') && set.flags.includes('indoorOnly')) set.flags = set.flags.filter((f) => !['outdoorOnly', 'indoorOnly'].includes(f));
  said.push(...set.flags.map((f) => FLAG_SAID[f]));
  said.push(...CATEGORIES.filter((c) => set.categories.includes(c.value)).map((c) => c.label));
  said.push(...TIMES_OF_DAY.filter((t) => set.times.includes(t.value)).map((t) => t.label));
  said.push(...found.filter((h) => h.field === 'neighborhoods' || h.field === 'borough').map((h) => h.label));
  if (set.when) said.push(WHEN[set.when][0].toUpperCase() + WHEN[set.when].slice(1));
  if (rest) said.push(`“${rest}”`);
  if (!said.length) return null;
  return { set, said };
}

/**
 * The state with what was understood set. It adds to the filters on screen
 * rather than clearing them, as tapping the same chips would, except that a
 * new borough clears the old borough's neighborhoods.
 */
export function applyHeard(set, state, today = todayIso()) {
  const next = { ...state, query: set.query || '' };
  if (set.borough && set.borough !== state.borough) {
    Object.assign(next, { borough: set.borough, neighborhoods: new Set(), zips: new Set() });
  }
  for (const key of ['categories', 'times', 'neighborhoods']) {
    if (set[key].length) next[key] = new Set([...next[key], ...set[key]]);
  }
  for (const flag of set.flags) {
    next[flag] = true;
    if (flag === 'freeOnly') next.paidOnly = false;
    if (flag === 'paidOnly') next.freeOnly = false;
    if (flag === 'outdoorOnly') next.indoorOnly = false;
    if (flag === 'indoorOnly') next.outdoorOnly = false;
  }
  if (set.when) return fromSaved({ ...savable(next, today), when: set.when }, next, today);
  return next;
}
