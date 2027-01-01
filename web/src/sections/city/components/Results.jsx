import Icon from '../../../shared/Icon.jsx';
import { useEffect, useRef, useState } from 'react';
import EventCard from './EventCard.jsx';
import { SORTS } from '../constants.js';
import { sourceRows, activeFilterSummary, groupByTime } from '../lib.js';
import { placeIdOf } from '../mapData.js';
import { localDay, useNow } from '../../../shared/store/clock.js';

/**
 * The result set: sort, source chips, cards grouped by time, and the empty state.
 *
 * The empty state is the part worth reading. With nine filters available it is
 * genuinely easy to leave two on and forget one, and a bare "no events" then
 * reads as a broken scraper. So it names the filters actually responsible and
 * offers a button to clear each — the difference between "this app is broken"
 * and "oh, I still had Free on". When no source answered at all it says that
 * instead, filters or not, and offers to ask again: an outage is not a quiet night.
 */
export default function Results({
  data, title, events, visible, filters, facets, neighborhoodLabels, sort, onSort,
  disabledSources, onToggleSource, onClearFilter, onPickNeighborhood,
  onAddToCalendar, onSaveDigest, savingDigest, savedKeys, onToggleSaved, onFollow, onRefresh,
  onHoverPlace, activePlaceId = null, activeEventKeys = null,
}) {
  // Open when something is muted, so a short count explains itself.
  const [showSources, setShowSources] = useState(false);
  const resultsRef = useRef(null);

  useEffect(() => {
    if (!activePlaceId && !activeEventKeys?.size) return;
    const el = resultsRef.current?.querySelector('.event-card.is-pin-active');
    el?.scrollIntoView?.({ block: 'nearest' });
  }, [activePlaceId, activeEventKeys]);
  // Every source the search asked, not only the ones that answered — a scraper
  // returning nothing is the case worth seeing, and counting events cannot
  // show it.
  const sources = sourceRows(events, data.sources);
  const silent = sources.filter((s) => s.state === 'silent');
  const answered = sources.filter((s) => s.state === 'ok');
  const unanswered = silent.length > 0 && answered.length === 0;
  const active = activeFilterSummary({ ...filters, disabledSources }, neighborhoodLabels);
  const now = useNow({ every: 60000 });
  const clock = new Date(now);
  const distinctDays = new Set(visible.map((e) => e._event_date).filter(Boolean));

  /**
   * Where the events actually are, when the chosen neighborhood has none.
   *
   * "I have a free afternoon and I don't want to drive to a different
   * neighborhood" is the question this app is being asked, and the honest
   * answer to it is sometimes "not here". But an empty Greenpoint reads as a
   * broken scraper unless the page can say that Williamsburg has fourteen —
   * and it already knows, because `facetCounts` lifts the neighborhood filter
   * to count each chip. Nothing new is computed; it was only never shown at the
   * moment it answers something.
   *
   * Capped at four. This is a nudge sideways, not a second set of controls.
   */
  const elsewhere = (() => {
    if (visible.length || !filters?.neighborhoods?.size || !facets?.neighborhoods) return [];
    return Object.entries(facets.neighborhoods)
      .filter(([key, n]) => n > 0 && !filters.neighborhoods.has(key))
      .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
      .slice(0, 4)
      .map(([key, count]) => ({ key, count, label: neighborhoodLabels?.[key] || key }));
  })();

  return (
    <section className="results" aria-labelledby="cityResultsTitle" ref={resultsRef}>
      {/* `data.summary` is not rendered. It restates, in three lines of prose,
          exactly what the source chips below say in one — "40 from Eventbrite,
          16 from NYC Events…" — and ends by suggesting the reader pick a
          neighborhood, which the chips now do with counts attached. It is
          still generated and still saved with a digest, where a sentence
          describing the day is the whole point and there are no chips. */}

      {/* The count lives in the controls bar, beside the day it belongs to.
          Repeating it here made three places on one screen say how many events
          there are, which is two more than the question deserves. */}
      {/* One line: where, how it is ordered, and a way to reach the sources.
          These were three stacked rows of small pills — a heading, a sort row
          and eleven source chips — between the filters and the first event.
          The sort belongs beside the scope it orders; the source chips are for
          muting a scraper that is misbehaving, which is a thing you do
          occasionally and not a thing you read past every time. */}
      <div className="results-header">
        <h2 id="cityResultsTitle">{title || data.neighborhood}</h2>

        {/* The server answered from a cached harvest and is fetching a fresh
            one behind it, so the page is instant instead of waiting on twelve
            sources. Said out loud rather than hidden: a listing quietly a few
            minutes old is fine, a listing quietly a few *hours* old is not, and
            the only way to tell the difference is to be told. */}
        {data.stale_seconds > 0 && (
          <span className="stale-note" title={data.refreshing ? 'A fresh harvest is running now' : undefined}>
            {data.stale_seconds < 3600
              ? `${Math.round(data.stale_seconds / 60)} min old`
              : `${Math.round(data.stale_seconds / 3600)} hr old`}
            {/* A saved answer shown on arrival isn't refreshed unless asked:
                opening the tab never starts a search (2026-11-06). */}
            {data.refreshing !== false ? ' · refreshing' : (
              <> · <button type="button" className="btn btn-ghost" onClick={onRefresh}>Refresh</button></>
            )}
          </span>
        )}

        {events.length > 0 && (
          <div className="sort-row">
            {SORTS.map((s) => (
              <button
                key={s.value}
                type="button"
                className={`sort-chip${sort === s.value ? ' active' : ''}`}
                onClick={() => onSort(s.value)}
              >
                {s.label}
              </button>
            ))}
          </div>
        )}

        {sources.length > 1 && (
          <button
            type="button"
            className={`source-toggle${disabledSources.size || silent.length ? ' has-muted' : ''}`}
            aria-expanded={showSources}
            onClick={() => setShowSources((open) => !open)}
          >
            {/* Three things this line can say, in order of what matters:
                you hid something, a scraper came back empty, or all is well. */}
            {disabledSources.size
              ? `${disabledSources.size} source${disabledSources.size === 1 ? '' : 's'} hidden`
              : silent.length
                ? `${answered.length} of ${answered.length + silent.length} sources answered`
                : `${sources.length} sources`}
            <span aria-hidden="true">{showSources ? ' ▾' : ' ▸'}</span>
          </button>
        )}
      </div>

      {/* Collapsed by default. The toggle above carries the state — it reads
          "2 sources hidden" in the warning color when anything is muted — so a
          short count still explains itself with the row shut. */}
      {sources.length > 1 && showSources && (
        <div role="group" aria-label="Filter by source" className="source-filter-row">
          {sources.map(({ source, count, state }) => (
            <button
              key={source}
              type="button"
              className={
                `source-chip${disabledSources.has(source) ? ' muted' : ''}`
                + (state === 'ok' ? '' : ` ${state}`)
              }
              /* Nothing to mute when a source returned nothing, so the control
                 is inert rather than a toggle that appears to do nothing. */
              disabled={state !== 'ok'}
              aria-pressed={state === 'ok' ? !disabledSources.has(source) : undefined}
              title={
                state === 'silent'
                  ? `${source} returned nothing for this search`
                  : state === 'unconfigured'
                    ? `${source} needs a key — it was not asked`
                    : undefined
              }
              onClick={state === 'ok' ? () => onToggleSource(source) : undefined}
            >
              {source}{' '}
              <span className="source-chip-count">
                {state === 'unconfigured' ? '—' : count}
              </span>
            </button>
          ))}
        </div>
      )}

      {Boolean(filters?.bbox) && visible.length > 0 && (
        <div className="active-area-bar" role="region" aria-label="Active map filter">
          <span className="active-area-note">
            Filtered to map area ({visible.length} of {events.length})
          </span>
          <button
            type="button"
            className="chip on active-area-clear"
            onClick={() => onClearFilter('bbox')}
          >
            Clear map area
          </button>
        </div>
      )}

      {/* Announced rather than shown — the count above is already visible, and a
          screen reader otherwise gets no signal that the grid changed. */}
      <p className="visually-hidden" role="status" aria-live="polite">
        {visible.length} of {events.length} events shown
      </p>

      {visible.length === 0 ? (
        <div className="no-events">
          {unanswered ? (
            <div role="alert">
              <p>
                {silent.length === 1 ? 'The one source asked did not answer' : `None of the ${silent.length} sources answered`},
                so there may be events this can&rsquo;t see.
              </p>
              <div className="empty-actions">
                <button type="button" className="btn" onClick={onRefresh}>Try again</button>
              </div>
            </div>
          ) : active.length > 0 ? (
            <>
              <p>
                <strong>{events.length}</strong> event{events.length === 1 ? '' : 's'} found,
                but none match your filters.
              </p>
              <p style={{ marginTop: 6, fontSize: 13, color: 'var(--muted)' }}>
                Currently filtering by {active.map((a) => a.label).join(' · ')}
              </p>
              {elsewhere.length > 0 && (
                <div className="empty-elsewhere">
                  <p>Nearby tonight:</p>
                  <div className="empty-actions">
                    {elsewhere.map((n) => (
                      <button
                        key={n.key}
                        type="button"
                        className="empty-action"
                        onClick={() => onPickNeighborhood(n.key)}
                      >
                        {n.label} <span className="source-chip-count">{n.count}</span>
                      </button>
                    ))}
                  </div>
                </div>
              )}

              <div className="empty-actions">
                {active.map((a) => (
                  <button
                    key={a.key}
                    type="button"
                    className="empty-action"
                    onClick={() => onClearFilter(a.key)}
                  >
                    Clear {a.label.split(':')[0].toLowerCase()}
                  </button>
                ))}
              </div>
            </>
          ) : (
            <p>No events found for this date. Try another day, or widen the area.</p>
          )}
        </div>
      ) : (
        /* Grouped by the part of the day, because "what is on when I am free"
           is the question being asked of a hundred cards, and no sort order
           answers it — whatever leads, the evening still has to be found by
           scanning. The sort still orders events within each band. */
        groupByTime(visible, { today: localDay(now), minute: clock.getHours() * 60 + clock.getMinutes() }).map((group) => (
          <div className="time-group" key={group.key}>
            <h3 className="time-group-head">
              {group.label}
              <span className="time-group-count">{group.events.length}</span>
            </h3>
            <div className="events-grid">
              {group.events.map((event, i) => {
                const pinActive = Boolean(
                  (activeEventKeys?.size && event.event_key && activeEventKeys.has(event.event_key))
                  || (activePlaceId && placeIdOf(event) === activePlaceId),
                );
                return (
                  <EventCard
                    key={`${event.source}-${event.title}-${event._event_date}-${i}`}
                    event={event}
                    showDay={distinctDays.size > 1}
                    onAddToCalendar={onAddToCalendar}
                    saved={savedKeys?.has(event.event_key)}
                    onToggleSaved={onToggleSaved}
                    onFollow={onFollow}
                    onHoverPlace={onHoverPlace}
                    pinActive={pinActive}
                  />
                );
              })}
            </div>
          </div>
        ))
      )}

      {visible.length > 0 && (
        <div className="digest-banner">
          <div>
            <strong>Save this as a digest</strong>
            <p>Keep tonight's list. Saved digests are backed up nightly.</p>
          </div>
          <button type="button" className="btn btn-primary" onClick={onSaveDigest} disabled={savingDigest}>
            {savingDigest ? 'Saving…' : <><Icon name="save" /> Save digest</>}
          </button>
        </div>
      )}
    </section>
  );
}
