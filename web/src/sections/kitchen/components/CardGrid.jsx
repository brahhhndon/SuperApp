import { useMemo } from 'react';
import RecipeCard from './RecipeCard.jsx';
import Icon from '../../../shared/Icon.jsx';
import { CATS, STATUSES, CUISINES, PROTEINS, EQUIPMENT } from '../constants.js';
import { computeCoverage } from '../utils.js';
import { fromSaved, isFiltered, nameFor, savable, understand } from '../find.js';
import Fold from '../../../shared/Fold.jsx';
import SavedSearches from '../../../shared/SavedSearches.jsx';
import WordsHint from '../../../shared/WordsHint.jsx';

const wordsOf = (q) => String(q || '').toLowerCase().split(/\s+/).filter(Boolean);
const titleHas = (r, words) => { const t = String(r.title || '').toLowerCase(); return words.every((w) => t.includes(w)); };

/**
 * The recipes that pass every filter, in the order chosen. The search box finds each word
 * on its own, anywhere in the recipe, its ingredients included ("salmon miso" finds the
 * salmon with miso in it), and those with every word in the title come first
 * (review, Dec 24 2026).
 */
function visible(recipes, f, pantry) {
  const words = wordsOf(f.q);
  let out = recipes.filter((r) => {
    if (f.cat !== 'All' && r.cat !== f.cat) return false;
    if (f.status && r.status !== f.status) return false;
    if (f.cuisine && r.cuisine !== f.cuisine) return false;
    if (f.protein && r.protein !== f.protein) return false;
    if (f.equip && !(r.equipment || []).includes(f.equip)) return false;
    if (f.favOnly && !r.fav) return false;
    if (words.length) {
      const hay = [r.title, r.cuisine, r.protein, r.notes, r.swaps, r.cat, r.ingredients].filter(Boolean).join(' ').toLowerCase();
      if (!words.every((w) => hay.includes(w))) return false;
    }
    return true;
  });
  const s = f.sort;
  // Recipes with nothing to compute coverage from (no ingredients) sort to the bottom
  // of the "most on hand" ordering rather than being treated as a 0% match.
  const coveragePct = (r) => computeCoverage(r, pantry)?.pct ?? -1;
  out.sort((a, b) =>
    s === 'az' ? a.title.localeCompare(b.title)
      : s === 'quick' ? ((a.prepTime || 0) + (a.cookTime || 0) || 999) - ((b.prepTime || 0) + (b.cookTime || 0) || 999)
        : s === 'rating' ? (b.rating || 0) - (a.rating || 0)
          : s === 'coverage' ? coveragePct(b) - coveragePct(a)
            : (b.added || 0) - (a.added || 0));
  if (!words.length) return out;
  return [...out.filter((r) => titleHas(r, words)), ...out.filter((r) => !titleHas(r, words))];
}

export default function CardGrid({ recipes, filters, setFilters, onOpen, onToggleFav, onAdd, onPickOne, pantry }) {
  const list = useMemo(() => visible(recipes, filters, pantry), [recipes, filters, pantry]);

  const set = (patch) => setFilters((f) => ({ ...f, ...patch }));
  // The search box read as filters ("quick vegetarian dinner"), offered, not applied.
  const heard = useMemo(() => understand(filters.q), [filters.q]);
  const sortLabel = {
    recent: '',
    az: 'A–Z',
    quick: 'Quickest',
    rating: 'Best rated',
    coverage: 'On hand',
  }[filters.sort] || '';
  const moreSummary = [filters.status, filters.cuisine, filters.protein, filters.equip, sortLabel]
    .filter(Boolean)
    .join(' · ');

  return (
    <div>
      <div className="controls">
        <div className="searchrow">
          <input
            enterKeyHint="search"
            autoCorrect="off"
            spellCheck={false}
            autoComplete="off"
            type="text"
            aria-label="Search recipes"
            placeholder="Try “quick dinner”"
            value={filters.q}
            onChange={(e) => set({ q: e.target.value })}
          />
          {/* From the bar that was fixed over the recipes (Nov 24). The icon alone
              on a phone, where the search box needs the width; named from --medium. */}
          {onPickOne && (
            <button type="button" className="btn pick-one" onClick={onPickOne}
              aria-label="Pick one for me" title="Pick one for me">
              <Icon name="spark" /><span className="pick-one-label">Pick one</span>
            </button>
          )}
          <button className="btn btn-primary" onClick={onAdd}>+ Add</button>
        </div>
        <WordsHint heard={heard} onApply={set} />

        <div className="chiprow" data-scroll-hint>
          <button
            className="chip"
            aria-pressed={filters.favOnly}
            onClick={() => set({ favOnly: !filters.favOnly })}
          >
            ♥ Favorites
          </button>
          {['All', ...CATS].map((c) => (
            <button
              key={c}
              className="chip"
              aria-pressed={filters.cat === c}
              onClick={() => set({ cat: c })}
            >
              {c}
            </button>
          ))}
        </div>

        <SavedSearches section="kitchen" value={savable(filters)} canSave={isFiltered(filters) && !heard}
          suggest={nameFor(filters)} onApply={(value) => setFilters(fromSaved(value))} />

        <Fold
          id="kitchen:more-filters"
          title="More filters"
          level={2}
          defaultOpen={false}
          summary={moreSummary || undefined}
          className="kitchen-more-filters"
        >
          <div className="filterline">
            <select aria-label="Filter by status" value={filters.status} onChange={(e) => set({ status: e.target.value })}>
              <option value="">Any status</option>
              {STATUSES.map((s) => <option key={s} value={s}>{s}</option>)}
            </select>
            <select aria-label="Filter by cuisine" value={filters.cuisine} onChange={(e) => set({ cuisine: e.target.value })}>
              <option value="">Any cuisine</option>
              {CUISINES.map((c) => <option key={c} value={c}>{c}</option>)}
            </select>
            <select aria-label="Filter by main ingredient" value={filters.protein} onChange={(e) => set({ protein: e.target.value })}>
              <option value="">Any main</option>
              {PROTEINS.map((p) => <option key={p} value={p}>{p}</option>)}
            </select>
            <select aria-label="Filter by equipment" value={filters.equip} onChange={(e) => set({ equip: e.target.value })}>
              <option value="">Any equipment</option>
              {EQUIPMENT.map((e2) => <option key={e2} value={e2}>{e2}</option>)}
            </select>
            <select aria-label="Sort recipes" value={filters.sort} onChange={(e) => set({ sort: e.target.value })}>
              <option value="recent">Newest first</option>
              <option value="az">A–Z</option>
              <option value="quick">Quickest first</option>
              <option value="rating">Best rated</option>
              <option value="coverage">Most ingredients on hand</option>
            </select>
          </div>
        </Fold>
      </div>

      {list.length ? (
        <div className="grid">
          {list.map((r) => <RecipeCard key={r.id} recipe={r} onOpen={onOpen} onToggleFav={onToggleFav} pantry={pantry} />)}
        </div>
      ) : (
        <div className="empty">
          <h3>Nothing here yet</h3>
          <p>Change the filters, or add a recipe to start filling this shelf.</p>
        </div>
      )}
    </div>
  );
}

export { visible };
