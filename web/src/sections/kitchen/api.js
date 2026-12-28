// The section prefix lives here and nowhere else. Every call below still says
// '/api/recipes' as it always did; this is what turns that into
// '/api/kitchen/recipes' so three backends can share one origin. In dev the
// Vite proxy strips it again; after Phase 4 one FastAPI process mounts it.
import { apiFetch, failureMessage } from '../../shared/api.js';
import { rememberCopy } from '../../shared/store/copies.js';

const BASE = '/api/kitchen';

async function req(url, opts, copy) {
  const res = await apiFetch(url.replace(/^\/api/, BASE), opts, copy);
  if (res.status === 204) return null;
  const body = await res.json().catch(() => null);
  if (!res.ok) {
    // The status and body ride on the error: a 409 carries the fresh recipe or
    // pantry, and the screen reloads from it.
    const err = new Error(failureMessage(res, body));
    err.status = res.status;
    err.body = body;
    throw err;
  }
  return body;
}

const JSON_HEADERS = { 'Content-Type': 'application/json' };

// The List as a write last answered it, kept as this device's copy too: with only reads kept,
// a tick came undone, or a list just built emptied, when the signal went right after it
// (Dec 28 2026). A read that left before the write must not put the older one back.
const LIST = `${BASE}/shopping`;
let written = null;
const keepList = (body) => {
  const list = body?.list || body;
  if (list?.items) { written = list; rememberCopy(LIST, list); }
};
async function writeList(path, opts) {
  try {
    const body = await req(`/api/shopping${path}`, opts);
    keepList(body);
    return body;
  } catch (err) {
    keepList(err.body);                    // a 404 or 409 carries the list as it is
    throw err;
  }
}

export const api = {
  // ── The week ───────────────────────────────────────────────────────────────
  listPlanned: (start, end) =>
    req(`/api/planned?start=${encodeURIComponent(start)}&end=${encodeURIComponent(end)}`),
  planMeal: (meal) => req('/api/planned', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(meal),
  }),
  unplanMeal: (id) => req(`/api/planned/${id}`, { method: 'DELETE' }),
  // `{ servings }`: how many a planned meal is for (null: as the recipe makes).
  patchPlanned: (id, changes) => req(`/api/planned/${id}`, {
    method: 'PATCH', headers: JSON_HEADERS, body: JSON.stringify(changes),
  }),
  shoppingList: (start, end) =>
    req(`/api/shopping-list?start=${encodeURIComponent(start)}&end=${encodeURIComponent(end)}`),

  // ── The List: one shopping list, shared by both phones ───────────────────
  // Every answer is the whole list, so a phone that writes also catches up.
  getShopping: async () => {
    const before = written;
    const list = await req('/api/shopping');
    if (written !== before) rememberCopy(LIST, written);
    return list;
  },
  // Another week than the list's is a 409 unless `replace` (the person said so).
  buildShopping: (start, end, { replace = false } = {}) => writeList('/build', {
    method: 'POST', headers: JSON_HEADERS, body: JSON.stringify(replace ? { start, end, replace } : { start, end }),
  }),
  addShoppingItem: (text) => writeList('/items', {
    method: 'POST', headers: JSON_HEADERS, body: JSON.stringify({ text }),
  }),
  // `{ checked }`, `{ aisle }` or `{ text }`, with `was` for what the screen saw:
  // a 409 carries the item and the list as they are; a 404 the list.
  patchShoppingItem: (id, changes) => writeList(`/items/${encodeURIComponent(id)}`, {
    method: 'PATCH', headers: JSON_HEADERS, body: JSON.stringify(changes),
  }),
  removeShoppingItem: (id) => writeList(`/items/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  clearCheckedShopping: (ids) => writeList('/clear-checked', {
    method: 'POST', headers: JSON_HEADERS, body: JSON.stringify({ ids }),
  }),
  restoreShopping: (ids) => writeList('/restore', {
    method: 'POST', headers: JSON_HEADERS, body: JSON.stringify({ ids }),
  }),

  listRecipes: () => req('/api/recipes'),
  createRecipe: (recipe) => req('/api/recipes', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(recipe),
  }),
  updateRecipe: (id, recipe) => req(`/api/recipes/${id}`, {
    method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(recipe),
  }),
  // Only the fields named (Nov 14): a heart, a star or a status no longer sends
  // the whole recipe back as it was loaded. `was` is what those fields were when
  // the screen loaded them; one changed since is a 409 with the fresh recipe.
  patchRecipe: (id, changes, was) => req(`/api/recipes/${id}`, {
    method: 'PATCH', headers: JSON_HEADERS, body: JSON.stringify(was ? { ...changes, was } : changes),
  }),
  // To the trash for 30 days, not away; restoreRecipe is its Undo.
  deleteRecipe: (id) => req(`/api/recipes/${id}`, { method: 'DELETE' }),
  listTrash: () => req('/api/recipes/trash'),
  restoreRecipe: (id) => req(`/api/recipes/trash/${id}/restore`, { method: 'POST' }),
  auditRecipe: (id, provider) => req(`/api/recipes/${id}/audit`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ provider }),
  }),
  improveRecipe: (id, request, provider) => req(`/api/recipes/${id}/improve`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ request, provider }),
  }),
  fetchRecipePhoto: (id) => req(`/api/recipes/${encodeURIComponent(id)}/fetch-photo`, { method: 'POST' }),

  getPantry: () => req('/api/pantry'),
  putPantry: (pantry) => req('/api/pantry', {
    method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(pantry),
  }),
  // Item by item, `{ add: { veg: [...] }, remove: { veg: [...] } }`, so two
  // phones editing the list at once both land. Answers with the whole list.
  patchPantry: (change) => req('/api/pantry', {
    method: 'PATCH', headers: JSON_HEADERS, body: JSON.stringify(change),
  }),

  addCookLog: (recipeId, entry) => req(`/api/recipes/${recipeId}/cook-log`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(entry),
  }),
  listCookLog: (recipeId) => req(`/api/recipes/${recipeId}/cook-log`),
  updateCookLog: (recipeId, logId, entry) => req(`/api/recipes/${recipeId}/cook-log/${logId}`, {
    method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(entry),
  }),
  deleteCookLog: (recipeId, logId) => req(`/api/recipes/${recipeId}/cook-log/${logId}`, { method: 'DELETE' }),

  generateIdeas: (body) => req('/api/generate/ideas', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
  }),
  generateComponents: (body) => req('/api/generate/components', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
  }),
  validateGenerated: (body) => req('/api/generate/validate', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
  }),
  // The free rungs and the model family each runs now (providers.js).
  // No saved copy: only a generation uses them, and that needs the network anyway.
  freeProviders: () => req('/api/generate/providers', undefined, { keep: false }),
};
