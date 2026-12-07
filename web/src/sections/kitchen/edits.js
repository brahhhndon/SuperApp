/**
 * What an edit actually changed, so a save sends only that (Nov 14 2026).
 *
 * The form used to PUT the whole recipe, so a field the cook never touched went
 * back as the sheet had loaded it, over whatever Notion or the other phone had
 * changed since. `changedFields` compares the form's result with the recipe as
 * the form opened it and returns the changed fields plus `was`, their values
 * then, for the server's check (a field changed underneath is a 409).
 *
 * The pantry's version, `pantryChange`, is the same idea for a list: what was
 * added and what was taken off, never the whole list.
 */

// The recipe's own fields the server's PATCH takes (kitchen/shape.py FIELD_COLUMNS
// plus the three lists).
export const PATCHABLE = [
  'title', 'cat', 'status', 'cuisine', 'protein', 'prepTime', 'cookTime', 'passiveTime',
  'passiveWhy', 'servings', 'difficulty', 'rating', 'fav', 'url', 'imageUrl', 'notes', 'swaps',
  'timeSaver', 'ingredients', 'instructions', 'equipment', 'tools', 'steps',
];

// Empty, missing, zero and false are one value (the form turns a blank time into
// 0, and the server treats 0 and none alike), and text compares trimmed.
function norm(value) {
  if (value === null || value === undefined || value === '' || value === 0 || value === false) return null;
  if (typeof value === 'string') return value.replace(/\r\n/g, '\n').trim() || null;
  if (Array.isArray(value)) return value.length ? JSON.stringify(value.map(norm)) : null;
  if (typeof value === 'object') {
    return JSON.stringify(Object.keys(value).sort().map((k) => [k, norm(value[k])]));
  }
  return value;
}

export const same = (a, b) => norm(a) === norm(b);

export function changedFields(base, next) {
  const changes = {};
  const was = {};
  for (const field of PATCHABLE) {
    if (!(field in (next || {}))) continue;
    if (same(base?.[field], next[field])) continue;
    changes[field] = next[field];
    was[field] = base?.[field] ?? null;
  }
  return { changes, was, any: Object.keys(changes).length > 0 };
}

const KINDS = ['veg', 'protein', 'pantry'];

/** The difference between two pantries as `{ add, remove }`, item by item. */
export function pantryChange(before, after) {
  const add = {};
  const remove = {};
  for (const kind of KINDS) {
    const was = before?.[kind] || [];
    const now = after?.[kind] || [];
    const added = now.filter((item) => !was.includes(item));
    const gone = was.filter((item) => !now.includes(item));
    if (added.length) add[kind] = added;
    if (gone.length) remove[kind] = gone;
  }
  return { add, remove, any: Object.keys(add).length + Object.keys(remove).length > 0 };
}
