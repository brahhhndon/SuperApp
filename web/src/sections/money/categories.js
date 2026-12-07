/**
 * Money's categories and their optional subcategories ("types": Bills ›
 * Internet and TV, Eating out › Coffee; 2026-11-06). GET /categories
 * lists each parent followed by its types; a type carries `parent` and has
 * its parent's kind (apps/money/migrations/010_subcategories.sql).
 *
 * A type counts in its parent everywhere a top-level category is shown, so
 * screens only need these for choosing and naming one.
 */

/**
 * Top-level categories, each with its types: [{ ...category, types: [...] }],
 * in the server's order. Hidden ones are left out, except `keep` (the one a
 * purchase or rule already has, so a select can still show it). `kinds`
 * narrows to those kinds ('spend', 'bills').
 */
export function grouped(categories, { kinds, keep } = {}) {
  const list = categories || [];
  const shown = (c) => !c.hidden || c.id === keep;
  return list
    .filter((c) => !c.parent && (!kinds || kinds.includes(c.kind)))
    .map((p) => ({ ...p, types: list.filter((c) => c.parent === p.id && shown(c)) }))
    .filter((p) => shown(p) || p.types.length > 0);
}

/** "Bills › Internet and TV" for a type, "Groceries" for a top-level one. */
export function categoryLabel(id, categories) {
  const list = categories || [];
  const c = list.find((x) => x.id === id);
  if (!c) return id || '';
  const parent = c.parent ? list.find((x) => x.id === c.parent) : null;
  return parent ? `${parent.name} › ${c.name}` : c.name;
}

/**
 * Whether a category is a bill: Bills itself or any of its types, by kind.
 * Before the list has arrived, Bills is still known by its id.
 */
export function isBill(id, categories) {
  if (!id) return false;
  const c = (categories || []).find((x) => x.id === id);
  return c ? c.kind === 'bills' : id === 'bills';
}
