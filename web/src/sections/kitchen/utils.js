import { coverLine, isHeading } from '@kitchen-lib/matcher.js';

export { fmtTime } from '@kitchen-lib/format.js';

export const statusClass = (s) => ({ 'In rotation': 's-rotation', 'Make this week': 's-week', 'Want to try': 's-try', Idea: 's-idea', Retired: 's-retired' }[s] || 's-idea');
export const stars = (n) => (n ? '★'.repeat(n) + '☆'.repeat(5 - n) : '');

// How many of a recipe's ingredient lines are already covered by on-hand produce/protein
// or pantry staples — shown as a badge on every recipe card and in the detail view, not
// just within the "Make Something" matching results. Unlike MakeSomethingTab's
// matchRecipes() (which requires at least one on-hand item to even list a recipe, since
// it's filtering for shopping relevance), this always returns a number when the recipe
// has ingredients — staples alone are a meaningful baseline ("you always have salt").
export function computeCoverage(recipe, pantry) {
  if (!recipe?.ingredients || !pantry) return null;
  const onHand = [...(pantry.veg || []), ...(pantry.protein || [])];
  const staples = pantry.pantry || [];
  const lines = recipe.ingredients.split('\n').map((l) => l.trim())
    .filter((l) => l && !isHeading(l));
  let have = 0, total = 0;
  lines.forEach((l) => {
    const c = coverLine(l, onHand, staples);
    if (!c) return; // no substantive parts on this line (e.g. "salt to taste", water)
    total++;
    if (c.covered) have++;
  });
  if (total === 0) return null;
  return { have, total, pct: Math.round((have / total) * 100) };
}

/** Ingredient lines in `recipe` not covered by `onHand` or `staples`. */
export function needToBuy(recipe, onHand, staples) {
  const lines = String(recipe?.ingredients || '').split('\n').map((l) => l.trim()).filter(Boolean);
  return lines.filter((line) => {
    const c = coverLine(line, onHand, staples);
    return c && !c.covered;
  });
}

// What a coverage bar says, in words. The bar itself is one color — the
// positive fill — and its length is the amount; the words carry the rest.
//
// It used to change color by band (blue at 100%, green from 70, the accent
// from 40, red below), with no legend anywhere: a reader saw blue, salmon and
// purple bars and had to guess that the hue meant "how ready to cook". The
// section audit (2026-11-06) asked for color that carries a meaning it says.
// `noun` adds "ingredients" where there is room for it (the recipe sheet).
export function coverageWords({ have, total }, noun = '') {
  const tail = noun ? ` ${noun}` : '';
  if (total > 0 && have >= total) return `All ${total}${tail} on hand`;
  if (have === 0) return `None of ${total}${tail} on hand`;
  return `Have ${have} of ${total}${tail}`;
}

// Instructions are stored as one step per line ("1. ...\n2. ..."), same shape the AI
// prompts ask for — but rendered as a single pre-wrapped block it reads as a wall of
// text with no visual separation. Splits into individual step strings for a proper
// list instead; strips any existing "1." / "1)" prefix since the list renders its own
// step numbers (so hand-typed steps without numbering still work).
export function splitSteps(instructions) {
  return (instructions || '')
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean)
    .map((line) => line.replace(/^\d+[.)]\s*/, ''));
}

// ── Cook mode: scaling and naming (docs/specs/recipe-box.md) ─────────────────

const VULGAR = { '¼': 0.25, '½': 0.5, '¾': 0.75, '⅓': 1 / 3, '⅔': 2 / 3, '⅛': 0.125, '⅜': 0.375, '⅝': 0.625, '⅞': 0.875 };
// "1-1/2" is a mixed number (1½), tried first so it is not read as a range
// from 1 to ½; "2-3", with no fraction after the hyphen, is still a range.
const NUM = '(?:\\d+-\\d+/\\d+|\\d+\\s+\\d+/\\d+|\\d+/\\d+|\\d+(?:\\.\\d+)?\\s*[¼½¾⅓⅔⅛⅜⅝⅞]|\\d+(?:\\.\\d+)?|[¼½¾⅓⅔⅛⅜⅝⅞])';
const LEADING = new RegExp(`^(\\s*)(${NUM})(?:\\s*(?:-|–|—|to)\\s*(${NUM}))?`);

const MEASURE = '(?:cups?|c|tablespoons?|tbsps?|tbs|teaspoons?|tsps?|pounds?|lbs?|ounces?|oz|fl oz|grams?|g|kilograms?|kg|milliliters?|ml|liters?|l|quarts?|qts?|pints?|pts?|gallons?|sticks?)';
// "350 C", "175-180 C": a number too high for cups is heat, and heat does not scale.
const NOT_HEAT = '(?!(?:\\d+\\s*(?:-|–|—|to)\\s*)?(?:\\d{3}|[2-9]\\d)\\s*c\\b)';
// "(240 g)", "/ 240 ml", "plus 2 tablespoons": the same amount again, or more of it.
const ALSO = new RegExp(`(\\(\\s*(?:about\\s+)?|/\\s*|\\+\\s*|\\bplus\\s+)${NOT_HEAT}(${NUM})(?:\\s*(?:-|–|—|to)\\s*(${NUM}))?(?=\\s*-?${MEASURE}\\b(?!\\.?\\s*each))`, 'gi');
const AMOUNT_IN_STEP = new RegExp(`(?<![\\d.])${NOT_HEAT}${NUM}\\s*-?${MEASURE}\\b`, 'i');

/** Whether a step's own words name a measured amount ("add 2 cups stock"), which scaling does not change. */
export const namesAnAmount = (step) => AMOUNT_IN_STEP.test(String(step || ''));

/** "1 1/2" and "1-1/2" → 1.5, "½" → 0.5, "2½" → 2.5, "0.75" → 0.75; NaN when it is not a number. */
export function parseAmount(text) {
  const t = String(text).trim();
  const mixed = /^(\d+)(?:\s+|-)(\d+)\/(\d+)$/.exec(t);
  if (mixed) return Number(mixed[1]) + Number(mixed[2]) / Number(mixed[3]);
  const frac = /^(\d+)\/(\d+)$/.exec(t);
  if (frac) return Number(frac[1]) / Number(frac[2]);
  const glyph = /^(\d+(?:\.\d+)?)?\s*([¼½¾⅓⅔⅛⅜⅝⅞])$/.exec(t);
  if (glyph) return Number(glyph[1] || 0) + VULGAR[glyph[2]];
  return Number(t);
}

/** An amount as a cook writes it: 1.5 → "1½", 0.333 → "⅓", 2 → "2", 2.4 → "2.4". */
export function formatAmount(n) {
  if (!Number.isFinite(n) || n <= 0) return String(n);
  const whole = Math.floor(n + 1e-9);
  const rest = n - whole;
  const glyph = Object.entries(VULGAR).find(([, v]) => Math.abs(v - rest) < 0.02);
  if (rest < 0.02) return String(whole);
  if (glyph) return `${whole || ''}${glyph[0]}`;
  return String(Math.round(n * 10) / 10);
}

// "1⁄2" with the slash many recipe sites write, and "1,500", as parse_line in grocery.py reads them.
const plainNumbers = (line) => String(line || '').replaceAll('\u2044', '/').replace(/(\d),(?=\d{3}\b)/g, '$1');

/**
 * An ingredient line with its leading amount scaled: ("1 1/2 cups flour", 2)
 * → "3 cups flour", ("2-3 cloves garlic", ½) → "1–1½ cloves garlic". A line
 * with no leading amount ("Salt to taste", a "Sauce:" header) is unchanged.
 * A second measure of a measured amount goes with it: "2 cups (240 g) flour" and
 * "1 cup plus 2 tbsp" doubled the first number alone (review, Dec 24 2026). A
 * package's size does not: "2 (14 oz) cans", "3 cans (14 oz)".
 */
export function scaleLine(line, factor) {
  if (!factor || factor === 1) return line;
  const plain = plainNumbers(line);
  const m = LEADING.exec(plain);
  if (!m) return line;
  const a = parseAmount(m[2]);
  if (!Number.isFinite(a)) return line;
  const times = (low, high) => (high && Number.isFinite(parseAmount(high))
    ? `${formatAmount(parseAmount(low) * factor)}–${formatAmount(parseAmount(high) * factor)}`
    : formatAmount(parseAmount(low) * factor));
  const rest = plain.slice(m[0].length);
  const measured = new RegExp(`^\\s*-?${MEASURE}\\b`, 'i').test(rest);
  return `${m[1]}${times(m[2], m[3])}${measured ? rest.replace(ALSO, (_, before, low, high) => before + times(low, high)) : rest}`;
}

const FILLER = new Set(['for', 'about', 'around', 'until', 'then', 'and', 'or', 'to', 'another', 'approximately',
  'roughly', 'at', 'least', 'more', 'in', 'on', 'with', 'a', 'an', 'the']);

// ── Times in a step, for cook mode's timers ─────────────────────────────────
//
// Every time a step names gets its own timer: "Rest 10 minutes, then bake 25
// minutes" offers two. A time is a number (2, 1.5, 1,5, 1/2, ½, 1½, 1 1/2), a
// unit (hours, hrs, h, minutes, mins, m, seconds, secs, s), and optionally a
// smaller unit straight after it, which is added ("1 hr 10 min", "1 hour and
// 15 minutes", "1h10m" are 70 and 75 minutes).
//
// A range ("5–7 minutes", "10 to 12 min", "1 to 1 1/2 hours") times its
// longer end, as docs/specs/recipe-box.md asks ("5–7 minutes" → 7): you check
// the food while the timer runs, and a rest or a rise is better long than
// short. A longer end past the twelve-hour cap ("marinate 2 to 24 hours")
// falls back to the shorter end, so the step still offers a timer.

const TIME_NUM = NUM.replace(/\(\?:\\\.\\d\+\)\?/g, '(?:[.,]\\d+)?');
const UNIT = '(hours?|hrs?|h|minutes?|mins?|m|seconds?|secs?|s)(?![a-z])\\.?';
const TIME_ONE = `(?<![\\d/.,¼½¾⅓⅔⅛⅜⅝⅞])(${TIME_NUM})(?:\\s*(?:-|–|—|to)\\s*(${TIME_NUM}))?[\\s-]*${UNIT}`;
const TIME_GAP = /^\s*(?:,\s*)?(?:and\s+)?$/i;
const MAX_TIMER = 12 * 3600;

const unitSeconds = (unit) => (/^h/i.test(unit) ? 3600 : /^m/i.test(unit) ? 60 : 1);
const timeAmount = (text) => parseAmount(/^\d+,\d+$/.test(text.trim()) ? text.replace(',', '.') : text);

/** Each "number unit" in a step, before compound times are joined. */
function timeParts(step) {
  const re = new RegExp(TIME_ONE, 'gi');
  const parts = [];
  for (let m = re.exec(step); m; m = re.exec(step)) {
    const per = unitSeconds(m[3]);
    const low = timeAmount(m[1]) * per;
    const high = m[2] ? timeAmount(m[2]) * per : low;
    if (Number.isFinite(low) && Number.isFinite(high)) {
      parts.push({ at: m.index, end: m.index + m[0].length, per, low: Math.min(low, high), high: Math.max(low, high) });
    }
  }
  return parts;
}

/**
 * Every time a step names, in order: [{ seconds, at, end, from, low, high }],
 * where `at`/`end` are where it sits in the step, `from` is where the time
 * before it ended (0 for the first), and `low`/`high` are a range's ends
 * (equal when it is not one). Empty when the step names none.
 */
export function timesIn(step) {
  const text = String(step || '');
  const joined = [];
  for (const part of timeParts(text)) {
    const last = joined[joined.length - 1];
    // "1 hr" then "10 min" with only a space, a comma or "and" between: one time.
    if (last && part.per < last.per && TIME_GAP.test(text.slice(last.end, part.at))) {
      Object.assign(last, { end: part.end, per: part.per, low: last.low + part.low, high: last.high + part.high });
    } else {
      joined.push({ ...part });
    }
  }
  return joined.flatMap(({ at, end, low, high }, n) => {
    const pick = high <= MAX_TIMER ? high : low;
    const seconds = Math.round(pick);
    const from = n ? joined[n - 1].end : 0;
    return seconds > 0 && seconds <= MAX_TIMER
      ? [{ seconds, at, end, from, low: Math.round(low), high: Math.round(high) }]
      : [];
  });
}

/**
 * A timer's name from its step, so it reads "Bake the bread" in the tray, not
 * "Timer 2": the step's words before the time it names, up to four, without
 * "for", "about" and the like. `fallback` when there are none. `time` is one
 * of timesIn(step), for a step with more than one; the first otherwise. Only
 * the words after the time before it count, so the second timer in "Cook 5
 * minutes, flip, cook 5 minutes more" is "Flip cook", not "Cook minutes …".
 */
export function timerName(step, fallback = 'Timer', time = timesIn(step)[0]) {
  const text = String(step || '');
  // The clause the time is in: "Coat salmon; bake at 425°F for 12 minutes" is "bake …".
  const lead = time ? text.slice(time.from || 0, time.at) : '';
  const clause = lead.split(/[;.]|\bthen\b/i).pop();
  const words = clause.replace(/[(),:]/g, ' ').split(/\s+/)
    .filter((w) => w && !/[\d¼½¾⅓⅔⅛⅜⅝⅞]/.test(w));          // no "425°F", no "2"
  while (words.length && FILLER.has(words[0].toLowerCase())) words.shift();
  while (words.length && FILLER.has(words[words.length - 1].toLowerCase())) words.pop();
  const name = words.slice(0, 4).join(' ');
  return name ? name.charAt(0).toUpperCase() + name.slice(1) : fallback;
}

const QUIET = new Set(['cup', 'cups', 'tbsp', 'tsp', 'tablespoon', 'tablespoons', 'teaspoon', 'teaspoons', 'pound', 'pounds',
  'ounce', 'ounces', 'large', 'small', 'medium', 'fresh', 'chopped', 'diced', 'minced', 'sliced', 'about', 'plus', 'whole',
  'divided', 'optional', 'taste', 'into', 'pieces', 'cloves', 'clove', 'pinch', 'grams', 'boneless', 'skinless', 'finely',
  'thinly', 'roughly', 'freshly', 'ground', 'more', 'some', 'with', 'each', 'extra']);

/** The words that name an ingredient, for finding it in a step: "2 lb chicken thighs, trimmed" → chicken, thigh. */
export function ingredientWords(line) {
  const name = String(line || '').replace(/\(.*?\)/g, ' ').split(',')[0].toLowerCase();
  return [...new Set(name.split(/[^a-zà-ÿ]+/)
    .filter((w) => w.length >= 4 && !QUIET.has(w))
    .map((w) => w.replace(/(es|s)$/, '')))];
}

/** The ingredient lines a step mentions, for showing their amounts in the step (Crouton's idea). */
export function ingredientsIn(step, lines) {
  const text = String(step || '').toLowerCase();
  return lines.filter((line) => {
    if (/^\s*[a-z ]+:\s*$/i.test(line)) return false;          // a "Sauce:" header
    return ingredientWords(line).some((w) => new RegExp(`\\b${w}`, 'i').test(text));
  });
}
