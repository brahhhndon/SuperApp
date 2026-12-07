import { useState } from 'react';
import Sheet from '../../../shared/Sheet.jsx';
import FilterChips from '../../../shared/FilterChips.jsx';
import { CATEGORIES, TIMES_OF_DAY } from '../constants.js';

/**
 * The phone's Filters sheet (docs/specs/nyc-today.md, "Filters sheet"):
 * category, price, area, time of day and sources, chosen as a batch. Nothing
 * on the page changes while it is open; the button says how many events the
 * choices would show ("Show 42") and applies them. Its own file, so it loads
 * when Filters is first tapped.
 *
 * `draftFrom` copies the page's filters in; `countFor(draft)` and
 * `facetsFor(draft)` are the page's own filter and counts, so the number on
 * the button is the number the list will have.
 */
export const FILTER_KEYS = ['categories', 'neighborhoods', 'zips', 'times', 'freeOnly', 'paidOnly',
  'outdoorOnly', 'indoorOnly'];

export function draftFrom(state, disabledSources) {
  const draft = { disabledSources: new Set(disabledSources) };
  for (const key of FILTER_KEYS) draft[key] = state[key] instanceof Set ? new Set(state[key]) : state[key];
  return draft;
}

export const emptyDraft = () => ({
  categories: new Set(), neighborhoods: new Set(), zips: new Set(), times: new Set(),
  freeOnly: false, paidOnly: false, outdoorOnly: false, indoorOnly: false, disabledSources: new Set(),
});

export default function FilterSheet({ open, initial, neighborhoods, sources, countFor, facetsFor, onApply, onClose }) {
  const [draft, setDraft] = useState(() => initial || emptyDraft());
  // Each opening starts from the page's filters (set while rendering, as React
  // advises for state that follows a prop). Shut (`initial` null), the last
  // draft stays drawn while the sheet slides away.
  const [seen, setSeen] = useState(initial);
  if (initial && initial !== seen) { setSeen(initial); setDraft(initial); }
  const facets = facetsFor(draft);
  const count = countFor(draft);
  const patch = (fields) => setDraft((d) => ({ ...d, ...fields }));
  const price = draft.freeOnly ? 'free' : draft.paidOnly ? 'paid' : '';
  const place = draft.outdoorOnly ? 'out' : draft.indoorOnly ? 'in' : '';
  const shownSources = (sources || []).filter((s) => s.state === 'ok');

  return (
    <Sheet open={open} onClose={onClose} scope="section-city" title="Filters" closeLabel="Close filters">
      <div className="filter-sheet">
        <FilterChips label="Category" multiple
          options={CATEGORIES.filter((c) => c.value !== 'all').map((c) => ({
            id: c.value, label: c.label, count: facets.categories[c.value] || 0 }))}
          value={[...draft.categories]}
          onChange={(ids) => patch({ categories: new Set(ids) })} />
        <FilterChips label="Price"
          options={[{ id: 'free', label: 'Free', count: facets.free }, { id: 'paid', label: 'Paid', count: facets.paid }]}
          value={price} anyLabel="Any"
          onChange={(id) => patch({ freeOnly: id === 'free', paidOnly: id === 'paid' })} />
        {neighborhoods.length > 0 && (
          <FilterChips label="Area" multiple
            options={neighborhoods.map((n) => ({ id: n.key, label: n.label, count: facets.neighborhoods[n.key] || 0 }))}
            value={[...draft.neighborhoods]}
            onChange={(ids) => patch({ neighborhoods: new Set(ids), ...(ids.length ? {} : { zips: new Set() }) })} />
        )}
        <FilterChips label="Time of day" multiple
          options={TIMES_OF_DAY.map((t) => ({ id: t.value, label: t.label, count: facets.times[t.value] || 0 }))}
          value={[...draft.times]}
          onChange={(ids) => patch({ times: new Set(ids) })} />
        <FilterChips label="Setting"
          options={[{ id: 'out', label: 'Outdoors', count: facets.outdoor }, { id: 'in', label: 'Indoors', count: facets.indoor }]}
          value={place} anyLabel="Any"
          onChange={(id) => patch({ outdoorOnly: id === 'out', indoorOnly: id === 'in' })} />
        {shownSources.length > 1 && (
          <FilterChips label="Sources" multiple
            options={shownSources.map((s) => ({ id: s.source, label: s.source, count: s.count }))}
            value={shownSources.map((s) => s.source).filter((s) => !draft.disabledSources.has(s))}
            onChange={(ids) => patch({ disabledSources: new Set(shownSources.map((s) => s.source).filter((s) => !ids.includes(s))) })} />
        )}
        <div className="filter-sheet-actions">
          <button type="button" className="btn btn-ghost" onClick={() => setDraft(emptyDraft())}>Reset</button>
          <button type="button" className="btn btn-primary" onClick={() => onApply(draft)}>
            {count === 0 ? 'Show none' : `Show ${count}`}
          </button>
        </div>
      </div>
    </Sheet>
  );
}
