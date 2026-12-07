import { useState } from 'react';
import { money } from '../../shared/api.js';
import ArrangeList from '../../shared/ArrangeList.jsx';

/**
 * Settings › Categories in your own order (Monarch's Settings › Categories
 * drag): the categories, and each one's subcategories, as the shared
 * ArrangeList draws them. Hold a row's grip and drag it, or use Move up and
 * Move down (the tap alternative CLAUDE.md rule 6 asks of every drag). Each
 * move is one save (POST /categories/order) and says so with an Undo, and
 * every list of categories in the app follows: the pickers, the filters,
 * Settings, Claude's sorting.
 *
 * categories: GET /categories' items (each parent, then its subcategories)
 * parents:    the top-level categories shown (spending and Bills, not hidden)
 * onChanged:  Settings reads its categories again
 */
export default function CategoryOrder({ categories, parents, onChanged }) {
  // The order shown: what the server last said, or a move on its way there.
  const [mine, setMine] = useState(null);           // { from, items }
  const items = mine?.from === categories ? mine.items : categories;
  const [said, setSaid] = useState(null);           // { text, undo }
  const [error, setError] = useState('');
  const shown = new Set(parents.map((p) => p.id));
  const levels = [
    { parent: null, label: 'Categories', rows: items.filter((c) => !c.parent && shown.has(c.id)) },
    ...items.filter((c) => !c.parent && shown.has(c.id)).map((p) => ({
      parent: p.id, label: `${p.name}’s subcategories`, name: p.name, rows: items.filter((c) => c.parent === p.id),
    })).filter((l) => l.rows.length > 1),
  ];

  const save = async (body, text, guess) => {
    setError('');
    setMine({ from: categories, items: guess });
    try {
      const r = await money.post('/categories/order', body);
      setMine({ from: categories, items: r.items });
      setSaid({ text, undo: r.undo });
      onChanged?.();
    } catch (err) {
      setMine(null);
      setError(err.message || 'Could not save the order.');
    }
  };
  // One level put in a new order: its rows as they now stand, the rest of
  // the list where it was, so the screen moves before the server answers.
  const place = (level, id, to) => {
    const ids = level.rows.map((c) => c.id);
    const from = ids.indexOf(id);
    if (from < 0 || to < 0 || to >= ids.length || from === to) return;
    ids.splice(to, 0, ...ids.splice(from, 1));
    const moved = level.rows.find((c) => c.id === id);
    // The level's rows take the places they held, in their new order.
    const slots = items.map((c, n) => (ids.includes(c.id) ? n : -1)).filter((n) => n >= 0);
    const guess = [...items];
    slots.forEach((n, k) => { guess[n] = items.find((c) => c.id === ids[k]); });
    // Subcategories go on standing under their parent.
    const tree = guess.filter((c) => !c.parent).flatMap((p) => [p, ...guess.filter((c) => c.parent === p.id)]);
    save({ ids, ...(level.parent ? { parent: level.parent } : {}) },
      `${moved?.name || 'It'} is now number ${to + 1} of ${ids.length}`, tree);
  };
  const undo = async () => {
    const back = said?.undo;
    if (!back) return;
    setError('');
    try {
      const r = await money.post('/categories/order', back);
      setMine({ from: categories, items: r.items });
      setSaid({ text: 'Undone', undo: null });
      onChanged?.();
    } catch (err) {
      setError(err.message || 'Could not undo that.');
    }
  };

  return (
    <div className="money-stack">
      <p className="money-dim">
        Hold a grip and drag, or use the arrows. Every list of categories follows this order.
      </p>
      {said && (
        <p className="money-said" role="status">
          {said.text}
          {said.undo && <button type="button" className="btn" onClick={undo}>Undo</button>}
        </p>
      )}
      {error && <p className="money-error" role="alert">{error}</p>}
      {levels.map((level) => (
        <section key={level.parent || 'top'} aria-label={level.label}>
          {level.parent && <h3 className="money-h3">{level.name}</h3>}
          <ArrangeList label={level.label} all={level.rows.map((c) => ({ id: c.id, name: c.name }))}
            onMove={(id, by) => place(level, id, level.rows.findIndex((c) => c.id === id) + by)}
            onPlace={(id, to) => place(level, id, to)} />
        </section>
      ))}
    </div>
  );
}
