import Icon from '../../../shared/Icon.jsx';
import { CATEGORIES, TIMES_OF_DAY } from '../constants.js';
import { addDays, todayIso, weekendStart } from '../lib.js';
import { applyHeard, fromSaved, isSearch, nameFor, savable, understand } from '../find.js';
import SavedSearches from '../../../shared/SavedSearches.jsx';
import WordsHint from '../../../shared/WordsHint.jsx';

/**
 * The controls, as direct manipulation rather than a sentence.
 *
 * What this replaces: six dropdowns arranged as "I want to go out **today** in
 * **Brooklyn** · **anywhere**. I want to see **anything** but only **anything
 * goes** at **any time**." That reads well and works badly for the person who
 * opens this every day. Every choice was two clicks — open the menu, pick —
 * with no indication of what any option would return until the menu was closed
 * and the page re-read. And nothing appeared at all until a Find Events button
 * was pressed.
 *
 * The reframe is that only **date** and **borough** need the server. Everything
 * else already filtered in the browser, instantly, over events the page was
 * holding — `filterEvents` in a useMemo. So the sentence was making the reader
 * ask permission for something that was free.
 *
 * Two consequences shape this file:
 *
 *   1. Date and borough sit apart, at the top, because they cost a fetch.
 *      Everything below them is instant and can be changed without thinking.
 *   2. Every option carries a live count from `facetCounts`, so the number is
 *      on the control *before* it is clicked. An option that would empty the
 *      page is disabled rather than discovered by trying it.
 */
export default function Controls({
  state, setState, boroughs, neighborhoods, facets, placed = null, total, shown, onClear, loading, placesPending = false,
  hasBbox = false,
}) {
  const patch = (fields) => setState((s) => ({ ...s, ...fields }));

  const toggleIn = (setName, value) => {
    setState((s) => {
      const next = new Set(s[setName]);
      if (next.has(value)) next.delete(value); else next.add(value);
      // Neighborhoods and zips are one choice: clearing the coarse half has to
      // clear the fine half, or an invisible zip filter survives the chip that
      // put it there.
      if (setName === 'neighborhoods' && next.size === 0) return { ...s, neighborhoods: next, zips: new Set() };
      return { ...s, [setName]: next };
    });
  };

  const today = todayIso();
  const isToday = state.date === today && !state.isWeekend;
  const isTomorrow = state.date === addDays(today, 1) && !state.isWeekend;

  const dayLabel = (() => {
    if (state.isWeekend) return 'This weekend';
    if (isToday) return 'Today';
    if (isTomorrow) return 'Tomorrow';
    const d = new Date(`${state.date}T12:00:00`);
    return d.toLocaleDateString(undefined, { weekday: 'long', month: 'short', day: 'numeric' });
  })();

  // The search box read as filters ("free music this weekend"), offered, not applied.
  const heard = understand(state.query, { neighborhoods, boroughs });

  const stepDay = (delta) => patch({ date: addDays(state.date, delta), isWeekend: false });

  const anyFilter = state.categories.size || state.neighborhoods.size || state.times.size
    || state.freeOnly || state.paidOnly || state.outdoorOnly || state.indoorOnly
    || state.query.trim() || hasBbox;


  return (
    <div className="controls" data-loading={loading ? 'true' : undefined}>
      {/* ── The two that cost a request ─────────────────────────────────── */}
      <div className="when-row">
        <div className="day-stepper">
          <button type="button" className="btn btn-icon" onClick={() => stepDay(-1)} aria-label="Previous day">‹</button>
          {/* The page's heading: the day being shown is what this screen is. */}
          <h1 className="day-label">{dayLabel}</h1>
          <button type="button" className="btn btn-icon" onClick={() => stepDay(1)} aria-label="Next day">›</button>
        </div>

        <div className="day-presets">
          <button
            type="button"
            className={isToday ? 'on' : ''}
            onClick={() => patch({ date: today, isWeekend: false })}
          >
            Today
          </button>
          <button
            type="button"
            className={isTomorrow ? 'on' : ''}
            onClick={() => patch({ date: addDays(today, 1), isWeekend: false })}
          >
            Tomorrow
          </button>
          <button
            type="button"
            className={state.isWeekend ? 'on' : ''}
            onClick={() => patch({ date: weekendStart(today), isWeekend: true })}
          >
            Weekend
          </button>
        </div>

        {boroughs.length > 1 && (
          <div className="borough-picker">
            {boroughs.map((b) => (
              <button
                key={b.key}
                type="button"
                className={state.borough === b.key ? 'on' : ''}
                onClick={() => patch({ borough: b.key, neighborhoods: new Set(), zips: new Set() })}
              >
                {b.label}
              </button>
            ))}
          </div>
        )}

        <label className="event-search">
          <span className="visually-hidden">Search these events</span>
          <input
            enterKeyHint="search"
            autoCorrect="off"
            spellCheck={false}
            autoComplete="off"
            type="search"
            placeholder="Search, or try “free music this weekend”"
            value={state.query}
            onChange={(e) => patch({ query: e.target.value })}
          />
        </label>

        <span className="result-tally" aria-live="polite">
          {loading ? 'Searching…' : (
            shown === total
              ? `${total} event${total === 1 ? '' : 's'}`
              : `${shown} of ${total}`
          )}
        </span>
      </div>

      <WordsHint heard={heard} onApply={(set) => setState((s) => applyHeard(set, s, today))} />

      <SavedSearches section="city" value={savable(state, today)} canSave={isSearch(state) && !heard}
        suggest={nameFor(state, neighborhoods, today)}
        onApply={(value) => setState((s) => fromSaved(value, s, today))} />

      {/* ── Everything below is instant ─────────────────────────────────── */}
      <div className="facet-rows">
        <FacetRow label="What">
          {CATEGORIES.filter((c) => c.value !== 'all').map((c) => (
            <Chip
              key={c.value}
              on={state.categories.has(c.value)}
              count={facets.categories[c.value] || 0}
              disabled={!facets.categories[c.value]}
              onClick={() => toggleIn('categories', c.value)}
            >
              <Icon name={c.icon} />
              {c.label}
            </Chip>
          ))}
        </FacetRow>

        {(() => {
          // A chip per neighborhood the search found anything in (`placed`), so the row
          // holds still while other filters change; one with nothing under them now is
          // disabled, not removed. A selected one always shows, so it can be turned off.
          const visibleNeighborhoods = neighborhoods.filter(
            (n) => !placed || placed.has(n.key) || state.neighborhoods.has(n.key),
          );
          if (!visibleNeighborhoods.length && !placesPending) return null;
          return (
            <FacetRow label="Where">
              {/* While the boroughs load: an invisible chip, so the row has its
                  height from the first frame and nothing below it moves. */}
              {placesPending && <span className="chip facet-pending" aria-hidden="true">&nbsp;</span>}
              {visibleNeighborhoods.map((n) => (
                <Chip
                  key={n.key}
                  on={state.neighborhoods.has(n.key)}
                  count={facets.neighborhoods[n.key] || 0}
                  disabled={!facets.neighborhoods[n.key]}
                  onClick={() => toggleIn('neighborhoods', n.key)}
                >
                  {n.label}
                </Chip>
              ))}
            </FacetRow>
          );
        })()}

        <FacetRow label="When">
          {TIMES_OF_DAY.map((t) => (
            <Chip
              key={t.value}
              on={state.times.has(t.value)}
              count={facets.times[t.value] || 0}
              disabled={!facets.times[t.value]}
              onClick={() => toggleIn('times', t.value)}
              title={t.hint}
            >
              <Icon name={t.icon} />
              {t.label}
            </Chip>
          ))}

          <span className="facet-gap" />

          <Chip
            on={state.freeOnly}
            count={facets.free}
            disabled={!facets.free}
            onClick={() => patch({ freeOnly: !state.freeOnly, paidOnly: false })}
          >
            <Icon name="free" />
            Free
          </Chip>
          <Chip
            on={state.outdoorOnly}
            count={facets.outdoor}
            disabled={!facets.outdoor}
            onClick={() => patch({ outdoorOnly: !state.outdoorOnly, indoorOnly: false })}
          >
            <Icon name="outdoor" />
            Outdoors
          </Chip>

          {anyFilter ? (
            <button type="button" className="clear-all" onClick={onClear}>
              Clear filters
            </button>
          ) : null}
        </FacetRow>
      </div>
    </div>
  );
}

function FacetRow({ label, children }) {
  return (
    <div className="facet-row">
      <span className="facet-label">{label}</span>
      <div className="facet-chips" data-scroll-hint>{children}</div>
    </div>
  );
}

/** One option. The count is the point: it is why this is not a dropdown.
 *  Module-level: defined inside Controls it was a new component every render,
 *  so React threw away each chip's DOM (and focus) on every keystroke. */
function Chip({ on, count, disabled, onClick, children, title }) {
  return (
    <button
      type="button"
      className={`chip${on ? ' on' : ''}${disabled ? ' out' : ''}`}
      aria-pressed={on}
      disabled={disabled && !on}
      onClick={onClick}
      title={title}
    >
      <span className="chip-label">{children}</span>
      {count !== undefined && <span className="chip-count">{count}</span>}
    </button>
  );
}
