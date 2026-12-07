import { lazy, Suspense, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { PlaceRow } from './parts.jsx';
import {
  ago, dayLabel, explorePlaces, GOOD_FOR, mapGroups, readExplore, recs, SCOPES, SORTS, TIERS, WHAT, whose, writeExplore, zonesOf,
} from './lib.js';
import { TripConfigContext } from './tripConfig.js';

// The map is the only part needing a map library, so it arrives on its own,
// and only once the map is asked for.
const TripMap = lazy(() => import('./TripMap.jsx'));

const PAGE = 30;
const INVIEW = 40;

/**
 * Every place friends named and guides ranked, to browse.
 *
 * One set of filters drives both the list and the map — what it is, where it
 * is, whose list it is on, Top / Standouts / All / Saved — so switching view
 * never changes the question. The filters are kept on this phone; the ♥ is
 * Notion's "Want to go", so it is the same on both phones.
 */
export default function Explore({ places, error, offline = null, todayIso, tripDays, onOpen }) {
  const [filters, setFilters] = useState(() => readExplore());
  const { friends } = useContext(TripConfigContext);   // whose lists the places carry, the lead first
  const [shown, setShown] = useState(PAGE);
  const [here, setHere] = useState(null);
  const [locating, setLocating] = useState(false);
  const [message, setMessage] = useState('');
  const [day, setDay] = useState(() => (tripDays.includes(todayIso) ? todayIso : tripDays[0] || null));
  const [inView, setInView] = useState(null);

  const set = useCallback((patch) => {
    setFilters((current) => {
      const next = { ...current, ...patch };
      writeExplore(next);
      return next;
    });
    setShown(PAGE);
  }, []);

  const locate = useCallback(() => {
    if (!globalThis.navigator?.geolocation) {
      setMessage('This browser cannot share a location.');
      return;
    }
    setLocating(true);
    setMessage('');
    globalThis.navigator.geolocation.getCurrentPosition(
      (pos) => { setLocating(false); setHere({ lat: pos.coords.latitude, lon: pos.coords.longitude }); },
      (err) => {
        setLocating(false);
        setMessage(err.code === 1
          ? 'Location is blocked for this site. Allow it in the browser’s settings to sort by distance.'
          : 'Could not find where you are. Sorted by distance from home instead.');
      },
      { enableHighAccuracy: true, timeout: 12000, maximumAge: 60000 },
    );
  }, []);

  // "Nearest me" asks where the phone is once, when chosen.
  useEffect(() => {
    if (filters.sort === 'me' && !here && !locating) locate();
  }, [filters.sort]); // eslint-disable-line react-hooks/exhaustive-deps

  const zones = useMemo(() => zonesOf(places), [places]);
  const results = useMemo(() => explorePlaces(places, filters, here), [places, filters, here]);
  const pinned = useMemo(
    () => mapGroups(results, { mode: filters.colorBy === 'day' ? 'day' : filters.colorBy === 'rating' ? 'rating' : 'friends', day }),
    [results, filters.colorBy, day],
  );
  const focus = useMemo(
    () => (filters.colorBy === 'day' ? pinned.filter((p) => p.group === 'today') : null),
    [pinned, filters.colorBy],
  );
  // The places the map is showing, in the list's own order.
  const visible = useMemo(() => (inView ? pinned.filter((p) => inView.has(p.id)) : pinned), [pinned, inView]);
  const legend = filters.colorBy === 'day'
    ? [{ id: 'today', label: day ? dayLabel(day) : 'That day' }, { id: 'planned', label: 'Other days' }, { id: 'other', label: 'Not planned' }]
    : filters.colorBy === 'friends' ? recs(friends[0]) : TIERS;

  if (error) return <p className="trip-banner" role="alert">{error}</p>;
  if (!places) return <p className="trip-dim">Loading the places…</p>;

  const toggleWhose = (who) => set({
    whose: filters.whose.includes(who) ? filters.whose.filter((w) => w !== who) : [...filters.whose, who],
  });
  const narrowed = filters.what || filters.zone || filters.whose.length || filters.shortlist || filters.openOnly
    || filters.cashOnly || filters.walkInOnly || filters.needsLook || filters.planned !== 'any' || filters.q
    || filters.goodFor || filters.openLate || filters.michelin;

  return (
    <section className="trip-explore" aria-label="Explore places">
      {offline && (
        <p className="trip-banner" role="status">
          <strong>No connection.</strong> The places as this phone last saw them, {ago(offline)}; open-now is unknown until it is back.
        </p>
      )}
      <input enterKeyHint="search" autoCorrect="off" spellCheck={false} autoComplete="off" type="search" className="trip-search" aria-label="Search places"
        placeholder={`Search ${places.length} places, notes, neighborhoods`}
        value={filters.q} onChange={(e) => set({ q: e.target.value })} />

      <div className="trip-seg" role="group" aria-label="Which places">
        {SCOPES.map((s) => (
          <button key={s.id} type="button" className={`trip-seg-btn${filters.scope === s.id ? ' is-on' : ''}`}
            aria-pressed={filters.scope === s.id} onClick={() => set({ scope: s.id })}>
            {s.id === 'saved' ? '♥ ' : ''}{s.label}
          </button>
        ))}
      </div>

      <div className="trip-filterset">
        <p className="trip-filter-label" id="trip-what">What</p>
        <div className="trip-filters" data-scroll-hint role="group" aria-labelledby="trip-what">
          <button type="button" className={`trip-filter${!filters.what ? ' is-on' : ''}`} aria-pressed={!filters.what}
            onClick={() => set({ what: '' })}>Everything</button>
          {WHAT.map((w) => (
            <button key={w.id} type="button" className={`trip-filter${filters.what === w.id ? ' is-on' : ''}`}
              aria-pressed={filters.what === w.id} onClick={() => set({ what: filters.what === w.id ? '' : w.id })}>
              {w.label}
            </button>
          ))}
        </div>
        <p className="trip-filter-label" id="trip-where">Where</p>
        <div className="trip-filters" data-scroll-hint role="group" aria-labelledby="trip-where">
          <button type="button" className={`trip-filter${!filters.zone ? ' is-on' : ''}`} aria-pressed={!filters.zone}
            onClick={() => set({ zone: '' })}>Anywhere</button>
          {zones.map(({ zone }) => (
            <button key={zone} type="button" className={`trip-filter${filters.zone === zone ? ' is-on' : ''}`}
              aria-pressed={filters.zone === zone} onClick={() => set({ zone: filters.zone === zone ? '' : zone })}>
              {zone}
            </button>
          ))}
        </div>
        <p className="trip-filter-label" id="trip-goodfor">Good for</p>
        <div className="trip-filters" data-scroll-hint role="group" aria-labelledby="trip-goodfor">
          <button type="button" className={`trip-filter${!filters.goodFor ? ' is-on' : ''}`} aria-pressed={!filters.goodFor}
            onClick={() => set({ goodFor: '' })}>Any time</button>
          {GOOD_FOR.map((g) => (
            <button key={g} type="button" className={`trip-filter${filters.goodFor === g ? ' is-on' : ''}`}
              aria-pressed={filters.goodFor === g} onClick={() => set({ goodFor: filters.goodFor === g ? '' : g })}>
              {g}
            </button>
          ))}
        </div>
        <p className="trip-filter-label" id="trip-whose">On whose list</p>
        <div className="trip-filters" data-scroll-hint role="group" aria-labelledby="trip-whose">
          {whose(friends).map((who) => (
            <button key={who} type="button" className={`trip-filter${filters.whose.includes(who) ? ' is-on' : ''}`}
              aria-pressed={filters.whose.includes(who)} onClick={() => toggleWhose(who)}>
              {who}
            </button>
          ))}
          {['Top 10 must-do', 'Splurge'].map((list) => (
            <button key={list} type="button" className={`trip-filter${filters.shortlist === list ? ' is-on' : ''}`}
              aria-pressed={filters.shortlist === list}
              onClick={() => set({ shortlist: filters.shortlist === list ? '' : list })}>{list}</button>
          ))}
          <button type="button" className={`trip-filter${filters.openOnly ? ' is-on' : ''}`} aria-pressed={filters.openOnly}
            onClick={() => set({ openOnly: !filters.openOnly })}>Open now</button>
          <button type="button" className={`trip-filter${filters.cashOnly ? ' is-on' : ''}`} aria-pressed={filters.cashOnly}
            onClick={() => set({ cashOnly: !filters.cashOnly })}>Cash only</button>
          <button type="button" className={`trip-filter${filters.walkInOnly ? ' is-on' : ''}`} aria-pressed={filters.walkInOnly}
            onClick={() => set({ walkInOnly: !filters.walkInOnly })}>No reservations</button>
          <button type="button" className={`trip-filter${filters.needsLook ? ' is-on' : ''}`} aria-pressed={filters.needsLook}
            onClick={() => set({ needsLook: !filters.needsLook })}>Needs a look</button>
          <button type="button" className={`trip-filter${filters.openLate ? ' is-on' : ''}`} aria-pressed={filters.openLate}
            onClick={() => set({ openLate: !filters.openLate })}>Open late</button>
          <button type="button" className={`trip-filter${filters.michelin ? ' is-on' : ''}`} aria-pressed={filters.michelin}
            onClick={() => set({ michelin: !filters.michelin })}>Michelin 2026</button>
          <button type="button" className={`trip-filter${filters.planned === 'off' ? ' is-on' : ''}`}
            aria-pressed={filters.planned === 'off'}
            onClick={() => set({ planned: filters.planned === 'off' ? 'any' : 'off' })}>Not in the plan</button>
        </div>
      </div>

      <div className="trip-explore-bar">
        <p className="trip-meta" role="status">
          {results.length} {results.length === 1 ? 'place' : 'places'}
          {narrowed && (
            <> · <button type="button" className="trip-textbtn"
              onClick={() => set({ q: '', what: '', zone: '', whose: [], shortlist: '', openOnly: false, cashOnly: false, walkInOnly: false, needsLook: false, planned: 'any', goodFor: '', openLate: false, michelin: false })}>clear filters</button></>
          )}
        </p>
        <label className="trip-sort">
          <span className="trip-key">Sort</span>
          <select value={filters.sort} onChange={(e) => set({ sort: e.target.value })}>
            {SORTS.map((s) => <option key={s.id} value={s.id}>{s.label}</option>)}
          </select>
        </label>
        <div className="trip-seg trip-seg-small" role="group" aria-label="Show as">
          <button type="button" className={`trip-seg-btn${filters.view === 'list' ? ' is-on' : ''}`}
            aria-pressed={filters.view === 'list'} onClick={() => set({ view: 'list' })}>List</button>
          <button type="button" className={`trip-seg-btn${filters.view === 'map' ? ' is-on' : ''}`}
            aria-pressed={filters.view === 'map'} onClick={() => set({ view: 'map' })}>Map</button>
        </div>
      </div>
      {locating && <p className="trip-meta" role="status">Finding you…</p>}
      {message && <p className="trip-meta" role="status">{message}</p>}

      {filters.view === 'map' ? (
        <>
          <div className="trip-filters" data-scroll-hint role="group" aria-label="Color the map by">
            {[['friends', 'By friends'], ['rating', 'By rating'], ['day', 'By day']].map(([id, label]) => (
              <button key={id} type="button" className={`trip-filter${filters.colorBy === id ? ' is-on' : ''}`}
                aria-pressed={filters.colorBy === id} onClick={() => set({ colorBy: id })}>{label}</button>
            ))}
          </div>
          {filters.colorBy === 'day' && (
            <div className="trip-filters" data-scroll-hint role="group" aria-label="Which day">
              {tripDays.map((d) => (
                <button key={d} type="button" className={`trip-filter${day === d ? ' is-on' : ''}`} aria-pressed={day === d}
                  onClick={() => setDay(d)}>{d === todayIso ? 'Today' : dayLabel(d)}</button>
              ))}
            </div>
          )}
          <div className="trip-mapsplit">
            <Suspense fallback={<p className="trip-dim" data-fallback="">Loading the map…</p>}>
              <TripMap places={pinned} legend={legend} onSelect={onOpen} onView={setInView} focus={focus} />
            </Suspense>
            <section className="trip-inview" aria-label="In view on the map">
              <p className="trip-meta" role="status">
                {visible.length} in view{visible.length > INVIEW ? ` · the best ${INVIEW}` : ''} — move the map to change them
              </p>
              <ul className="trip-results" aria-label="Places in view">
                {visible.slice(0, INVIEW).map((p) => <PlaceRow key={p.id} place={p} onOpen={onOpen} />)}
              </ul>
            </section>
          </div>
        </>
      ) : (
        <ul className="trip-results" aria-label="Places">
          {results.slice(0, shown).map((p) => <PlaceRow key={p.id} place={p} onOpen={onOpen} />)}
          {results.length === 0 && (
            <li className="trip-dim">
              {filters.scope === 'saved' ? 'Nothing saved yet. Tap ♡ Save on a place to keep it here.' : 'Nothing matches.'}
            </li>
          )}
        </ul>
      )}
      {filters.view === 'list' && results.length > shown && (
        <button type="button" className="trip-more" onClick={() => setShown((n) => n + PAGE)}>
          Show {Math.min(PAGE, results.length - shown)} more of {results.length - shown}
        </button>
      )}
    </section>
  );
}
