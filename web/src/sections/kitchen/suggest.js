import { computeCoverage } from './utils.js';
import { iso } from './week.js';

/**
 * Which dinner to offer: the one set of rules for This week's "Suggest
 * weeknights" and Today's dinner card (shared/DinnerCard.jsx). The recipes'
 * own times, stars and pantry match decide; no model is asked.
 */

export const DAY_NAMES = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];

function scoreRecipe(recipe, pantry) {
  return (computeCoverage(recipe, pantry)?.pct || 0)
    + (recipe.fav ? 25 : 0)
    + ((recipe.rating || 0) * 4);
}

function scoredCandidates(recipes, pantry) {
  return (recipes || [])
    .filter((r) => r && r.id && r.status !== 'Retired')
    .map((r) => ({ recipe: r, score: scoreRecipe(r, pantry) }))
    .sort((a, b) => {
      if (b.score !== a.score) return b.score - a.score;
      const byTitle = String(a.recipe.title || '').localeCompare(String(b.recipe.title || ''));
      return byTitle || String(a.recipe.id).localeCompare(String(b.recipe.id));
    })
    .map((entry) => entry.recipe);
}

export function dinnerCandidates(recipes, pantry) {
  const dinners = (recipes || []).filter(
    (r) => r && r.id && r.status !== 'Retired' && (!r.cat || /dinner|main/i.test(r.cat)),
  );
  return scoredCandidates(dinners, pantry);
}

/** Start to finish, waiting included; 0 when the recipe says no times. */
export const minutesToTable = (r) => (r?.prepTime || 0) + (r?.cookTime || 0) + (r?.passiveTime || 0);

export const WEEKNIGHT_MINUTES = 45;
export function isQuick(recipe, limit = WEEKNIGHT_MINUTES) {
  const minutes = minutesToTable(recipe);
  return minutes > 0 && minutes <= limit;
}

/** The pool turned by `seed`: quick ones first, and in each half what was planned lately last. */
function inOrder(pool, { seed = 0, recent = [], planned = [], limit = WEEKNIGHT_MINUTES }) {
  const offset = ((seed % pool.length) + pool.length) % pool.length;
  const lately = new Set(recent);
  const already = new Set(planned);
  const rank = (r) => (already.has(r.id) ? 4 : (isQuick(r, limit) ? 0 : 2) + (lately.has(r.id) ? 1 : 0));
  return [...pool.slice(offset), ...pool.slice(0, offset)]
    .map((recipe) => ({ recipe, rank: rank(recipe) }))
    .sort((a, b) => a.rank - b.rank)               // a stable sort: the turned order stays within a rank
    .map((entry) => entry.recipe);
}

const TABLE_BY = 20;                                // a weekend's dinner may take until eight

/** Dinners for tonight, the one to offer first at the front; another day starts further on. */
export function dinnersForTonight({ recipes, pantry, recent = [], now = new Date() }) {
  const pool = dinnerCandidates(recipes, pantry);
  if (!pool.length) return [];
  const weekend = now.getDay() === 0 || now.getDay() === 6;
  const left = (TABLE_BY - now.getHours()) * 60 - now.getMinutes();
  return inOrder(pool, {
    seed: Math.round(Date.UTC(now.getFullYear(), now.getMonth(), now.getDate()) / 86400000),
    recent,
    limit: weekend ? Math.max(WEEKNIGHT_MINUTES, left) : WEEKNIGHT_MINUTES,
  });
}

/**
 * Deterministically propose recipes for open weeknights (Mon–Fri) that have no
 * planned meal, no Date Night reservation (`!has_dining`), and no Trip day
 * (`!has_trip`) and nothing blocking the evening (`!has_block`: a work dinner), from `today`
 * on: a dinner is not suggested for a night that is over.
 * Rotates cleanly when `seed` increments and avoids duplicates across the week. What was
 * planned lately (`recent`, recipe ids) comes last, so the same five dinners are not
 * suggested every week (review, Dec 24 2026). Dinners ready within WEEKNIGHT_MINUTES come
 * before longer ones: it offered a five-hour soup for a Wednesday (review, Dec 27 2026).
 */
export function suggestWeeknights({ days, byDate, stripByDate, recipes, pantry, seed = 0, today = '', recent = [] }) {
  const pool = dinnerCandidates(recipes, pantry);
  if (!pool.length || !Array.isArray(days)) return [];

  const openDays = days.filter((day) => {
    const dow = (day.getDay() + 6) % 7;
    if (dow >= 5) return false;
    const date = iso(day);
    if (date < today) return false;
    if ((byDate?.[date]?.length || 0) > 0) return false;
    const strip = stripByDate?.[date];
    if (strip?.has_dining || strip?.has_trip || strip?.has_block) return false;
    return true;
  });

  if (!openDays.length) return [];

  const planned = Object.values(byDate || {}).flat().map((m) => m?.recipeId).filter(Boolean);
  const ordered = inOrder(pool, { seed, recent, planned });

  return openDays.slice(0, ordered.length).map((day, index) => ({
    date: iso(day),
    dayName: DAY_NAMES[(day.getDay() + 6) % 7],
    dayNum: day.getDate(),
    recipe: ordered[index],
  }));
}

/** How far to turn the pool for a week: a full week's dinners further each week. */
export function weekSeed(start) {
  return Math.round(Date.UTC(start.getFullYear(), start.getMonth(), start.getDate()) / (7 * 86400000)) * 5;
}
export const LATELY_DAYS = 21;
