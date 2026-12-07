import { grouped } from './categories.js';

/**
 * A select's options for Money's categories: a category without types is
 * one option; one with types is a group named for it, holding the category
 * itself first ("Bills (any)", or "All bills" in a filter) and then its
 * types. iOS draws a group as a heading over its options, and a desktop
 * browser indents them, so a type always reads under its parent.
 */
export default function CategoryOptions({ categories, kinds, keep, filter = false }) {
  return grouped(categories, { kinds, keep }).map((p) => (p.types.length ? (
    <optgroup key={p.id} label={p.name}>
      <option value={p.id}>{filter ? `All ${p.name.toLowerCase()}` : `${p.name} (any)`}</option>
      {p.types.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
    </optgroup>
  ) : <option key={p.id} value={p.id}>{p.name}</option>));
}
