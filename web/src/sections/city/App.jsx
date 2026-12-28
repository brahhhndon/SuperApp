import { useBackOnline } from '../../shared/store/status.js';
import PullToRefresh from '../../shared/PullToRefresh.jsx';
import { Suspense, lazy, useCallback, useEffect, useEffectEvent, useMemo, useRef, useState } from 'react';
import './city-split.css';
import * as api from './api.js';
import Controls from './components/Controls.jsx';
import Results from './components/Results.jsx';
import { FollowingStrip } from './components/Follows.jsx';
// The drawer behind a card's Follow loads when one is first tapped.
const FollowSheet = lazy(() => import('./components/FollowSheet.jsx'));
// The map, its pin sheet and the phone's filter sheet load when first opened:
// a reader who only ever reads the list never downloads a map library.
const CityMap = lazy(() => import('./components/CityMap.jsx'));
const PlaceSheet = lazy(() => import('./components/PlaceSheet.jsx'));
const FilterSheet = lazy(() => import('./components/FilterSheet.jsx'));
import { openCalendarFile } from '../../shared/calendarFile.js';
import FilterChips from '../../shared/FilterChips.jsx';
import { FINE, atLeast, useMediaQuery } from '../../shared/breakpoints.js';
import { fromSearch, replaceSearch, toSearch } from './urlState.js';
import { placeIdOf, pointOf, withPins } from './mapData.js';
import { dayDate } from '../../shared/time.js';
import {
  EVENT_STATUS_WORDS, activeFilterSummary, eventStatus, filterEvents, visibleEvents, facetCounts, sourceRows, todayIso, inBorough,
} from './lib.js';

/**
 * NYC Today.
 *
 * The port of `apps/city/index.html` — 2,733 lines of hand-written HTML with a
 * 1,200-line inline script and no tests. What that page kept in module-level
 * `let`s and read back out of the DOM lives here as one state object; what it
 * computed inline lives in `lib.js`, where it is tested.
 *
 * Two things did not come across, both deliberately:
 *
 *   - **The light/dark toggle.** The shell and the other two sections are
 *     dark-only, so a light city inside them reads as a rendering fault. See
 *     the note in `shared/tokens.css`.
 *   - **The OpenRouter API-key panel.** It stored a key in `localStorage` and
 *     posted it with every search. The shared `core/llm.py` owns provider
 *     credentials for all three sections now, so a key typed into the browser
 *     is both redundant and the one place in the app that handled a secret.
 */

// Borough-neutral on purpose. The registry drives which boroughs are on, and
// naming one here would go quietly wrong the moment a second is enabled —
// which is a one-line change in .env.
const LOADING_MESSAGES = [
  'Scanning local venues, Eventbrite, Dice, and more…',
  'Checking neighborhood event calendars…',
  "Searching for tonight's concerts and shows…",
  'Reading the listings blogs…',
];

// Long enough that stepping through days is one search, short enough that a
// single click still feels immediate.
const SEARCH_SETTLE_MS = 250;

const roundBounds = (b) => (Array.isArray(b) && b.length === 4 && b.every(Number.isFinite)
  ? b.map((n) => Number(n.toFixed(4)))
  : null);

const initialState = () => ({
  query: '',
  date: todayIso(),
  isWeekend: false,
  borough: 'brooklyn',
  neighborhood: '',
  neighborhoods: new Set(),
  zips: new Set(),
  categories: new Set(),
  times: new Set(),
  freeOnly: false,
  paidOnly: false,
  outdoorOnly: false,
  indoorOnly: false,
});

/** A saved event's status as of saving, in words: "Sold out", "Cancelled" or
 *  "Moved". Nothing for an ordinary one. Nothing asks the source again: NYC
 *  Today waits to be asked (Nov 6). */
function SavedStatus({ event }) {
  const status = eventStatus(event);
  if (!status) return null;
  return <span className={`saved-status is-${status}`}>{EVENT_STATUS_WORDS[status]}</span>;
}

/** The filters, view and open event a link or a reload brought (urlState.js). Read once, on arrival. */
function arrival() {
  let search = '';
  try { search = window.location.search; } catch { /* no address to read */ }
  let isDesktop = true;
  let isPhone = false;
  try {
    if (typeof window.matchMedia === 'function') {
      isDesktop = window.matchMedia(atLeast('large')).matches;
      const expanded = window.matchMedia(atLeast('expanded')).matches;
      isPhone = !isDesktop && !expanded;
    }
  } catch { /* fallback defaults */ }
  const restored = fromSearch(search, initialState(), { isDesktop, isPhone });
  restored.namedBorough = new URLSearchParams(search).has('b');
  return restored;
}

export default function CityApp() {
  const [restored] = useState(arrival);
  const [state, setState] = useState(restored.state);
  // `/api/boroughs` answers { default, boroughs: [{ key, label, enabled,
  // neighborhoods: [{ key, label, zips }] }] }. It returns every borough it
  // knows about with a flag, so only the enabled ones are offered — a disabled
  // one in the picker would search nothing and look broken.
  const [registry, setRegistry] = useState({ boroughs: [] });
  // Whether the two small first requests have answered. Until they have, the
  // rows they fill keep their space (Controls, the saved strip): appearing
  // late, they pushed the page down 58px (a 0.075 layout shift on a phone).
  const [registryLoaded, setRegistryLoaded] = useState(false);
  const [savedLoaded, setSavedLoaded] = useState(false);
  // Keyed by event_key so a card can ask "am I saved?" without a scan, and so
  // the star flips the instant it is tapped rather than after a round trip.
  const [savedKeys, setSavedKeys] = useState(new Set());
  const [savedEvents, setSavedEvents] = useState([]);
  const [showSaved, setShowSaved] = useState(false);
  const [data, setData] = useState(null);
  const [events, setEvents] = useState([]);
  // Starts loading, not idle: the page searches on arrival, so an idle state
  // renders nothing at all for the length of the settle delay — a blank flash
  // on every visit. There is no longer any path that reaches this component
  // without a search following.
  // peeking (asking for a saved answer) | idle (none: waiting to be asked) |
  // loading (a real search) | ready | error
  const [status, setStatus] = useState('peeking');
  const [error, setError] = useState('');
  // The request that failed, for Try again: the same day and place, asked the same way.
  const [failed, setFailed] = useState(null);
  const [toast, setToast] = useState('');
  const [sort, setSort] = useState(restored.sort);
  const [disabledSources, setDisabledSources] = useState(new Set());
  // Sources a link hid, applied to the first result set (a new one clears them).
  const linkMuted = useRef(restored.muted.size ? restored.muted : null);
  const [defaultBorough, setDefaultBorough] = useState('brooklyn');
  // List, split (desktop >= 1200px) or map (docs/specs/nyc-today.md).
  const isDesktop = useMediaQuery(atLeast('large'));
  const isExpanded = useMediaQuery(atLeast('expanded'));
  const finePointer = useMediaQuery(FINE);
  const [view, setView] = useState(restored.view);
  const effectiveView = view === 'split' && !isDesktop ? (isExpanded ? 'map' : 'list') : view;
  const [mapUsed, setMapUsed] = useState(restored.view === 'map' || restored.view === 'split');
  const [foundPins, setFoundPins] = useState(() => new Map());
  const mergeFoundPins = useCallback((entries) => {
    if (!entries?.length) return;
    setFoundPins((prev) => new Map([...prev, ...entries]));
  }, []);
  const [bbox, setBbox] = useState(restored.bbox);
  const [filterByBounds, setFilterByBounds] = useState(Boolean(restored.filterByBounds));
  const [pendingBounds, setPendingBounds] = useState(null);
  const [hoveredPlaceId, setHoveredPlaceId] = useState(null);
  // The events of the pin last tapped (one place), and the first's key for the address.
  const [picked, setPicked] = useState(null);
  const [placeUsed, setPlaceUsed] = useState(false);
  const [openKey, setOpenKey] = useState(restored.open);
  // Where "Near me" found you: [lon, lat], or null. Asked only on that tap.
  const [me, setMe] = useState(null);
  // The phone's Filters sheet: the draft it opens with, or null when shut.
  const [filterDraft, setFilterDraft] = useState(null);
  const [filtersUsed, setFiltersUsed] = useState(false);
  const [loadingMessage, setLoadingMessage] = useState(LOADING_MESSAGES[0]);
  const [savingDigest, setSavingDigest] = useState(false);
  // Follows (components/Follows.jsx): null until the server answers.
  const [followData, setFollowData] = useState(null);
  const [followFor, setFollowFor] = useState(null);          // the event whose sheet is open
  // Kept mounted once opened, so it can animate closed.
  const [sheetUsed, setSheetUsed] = useState(false);
  // `?following=1` opens the list: the follows push links here.
  const [showFollowing, setShowFollowing] = useState(() => {
    try { return new URLSearchParams(window.location.search).get('following') === '1'; } catch { return false; }
  });
  const [followBusy, setFollowBusy] = useState(false);
  const [importing, setImporting] = useState(false);
  // An Undo offered with the toast: a function, or null.
  const [undo, setUndo] = useState(null);
  // One message at a time: a new one takes the last one's Undo away with it.
  const say = (text, undoIt = null) => { setToast(text); setUndo(() => undoIt); };

  // The server owns which boroughs exist and which are switched on, so enabling
  // one is a config change there with no edit here.
  useEffect(() => {
    let canceled = false;
    api.fetchBoroughs()
      .then((payload) => {
        if (canceled) return;
        setRegistry({ boroughs: (payload.boroughs || []).filter((b) => b.enabled) });
        if (payload.default) setDefaultBorough(payload.default);
        // A link that named its borough keeps it.
        if (payload.default && !restored.namedBorough) setState((s) => ({ ...s, borough: payload.default }));
      })
      .catch(() => { /* The controls still render, with no boroughs to pick. */ })
      .finally(() => { if (!canceled) setRegistryLoaded(true); });
    return () => { canceled = true; };
  }, [restored.namedBorough]);

  // Cycle the loading copy. Ten sources take a while and a static spinner for
  // fifteen seconds reads as a hang.
  useEffect(() => {
    if (status !== 'loading') return undefined;
    let i = 0;
    const timer = setInterval(() => {
      i = (i + 1) % LOADING_MESSAGES.length;
      setLoadingMessage(LOADING_MESSAGES[i]);
    }, 2500);
    return () => clearInterval(timer);
  }, [status]);

  useEffect(() => {
    if (!toast) return undefined;
    // Longer when it carries an Undo, so there is time to reach it.
    const timer = setTimeout(() => { setToast(''); setUndo(null); }, undo ? 6000 : 3000);
    return () => clearTimeout(timer);
  }, [toast, undo]);

  /** Every neighborhood across the enabled boroughs. */
  const allNeighborhoods = useMemo(
    () => registry.boroughs.flatMap((b) => b.neighborhoods || []),
    [registry],
  );

  const neighborhoodsFor = useCallback(
    (borough) => registry.boroughs.find((b) => b.key === borough)?.neighborhoods || [],
    [registry],
  );

  /**
   * The zips offered under the neighborhood slot: the union across everything
   * selected, so picking two neighborhoods offers the zips of both. Sorted,
   * because a set's iteration order is insertion order and the chips would
   * otherwise reshuffle as neighborhoods are toggled.
   */
  const zipsForSelected = useMemo(() => {
    const zips = new Set();
    for (const n of allNeighborhoods) {
      if (state.neighborhoods.has(n.key)) for (const z of n.zips || []) zips.add(z);
    }
    return [...zips].sort();
  }, [allNeighborhoods, state.neighborhoods]);

  const neighborhoodLabels = useMemo(() => {
    const labels = {};
    for (const n of allNeighborhoods) labels[n.key] = n.label;
    return labels;
  }, [allNeighborhoods]);

  // Deliberately permissive: the request asks for the whole day and the browser
  // narrows it. Sending the filters too would mean the chips were narrowing a
  // set the server had *already* narrowed on different terms, so a count could
  // never be trusted and turning a filter off could not restore what it hid
  // without another round trip. One fetch per day, every chip instant.
  // Which request is current. A search costs twelve upstream fetches and a
  // model call, so latency varies by seconds — and the day stepper invites
  // holding down an arrow. Without this, three clicks fire three searches and
  // whichever finishes last paints, which is not necessarily the day on screen.
  const requestSeq = useRef(0);

  // `mode`: 'peek' asks only for an answer already on the server (free, no
  // source asked); 'find' searches, served from a recent answer if there is
  // one; 'refresh' asks every source again.
  const search = useCallback(async ({ date, borough, isWeekend }, mode = 'find') => {
    if (!date) return;
    const seq = (requestSeq.current += 1);
    const current = () => requestSeq.current === seq;
    setStatus(mode === 'peek' ? 'peeking' : 'loading');
    setError('');
    try {
      // Only what the server reads. The seven filter fields that used to be
      // here — categories, the four booleans, zip_codes, time_of_day — were
      // sent as empty on every request and ignored on arrival: filtering lives
      // in `filterEvents` below, so a chip takes effect without another
      // twenty-source fan-out. Sending them made the request look like it
      // scoped the search, which is the thing that took a while to see.
      const payload = await api.searchEvents({
        neighborhood: '',
        borough,
        date,
        is_weekend: isWeekend,
        ...(mode === 'peek' ? { cached_only: true } : {}),
        ...(mode === 'refresh' ? { refresh: true } : {}),
      });
      if (!current()) return;
      if (payload?.not_searched) {
        setData(null);
        setEvents([]);
        setStatus('idle');
        return;
      }
      setData(payload);
      setEvents(payload.events || []);
      // A new result set means the old source chips no longer apply — leaving
      // them on silently hides sources the reader never muted for this search.
      // The first, from a link, keeps the sources the link hid.
      setDisabledSources(linkMuted.current || new Set());
      linkMuted.current = null;
      setStatus('ready');
    } catch (err) {
      // A superseded request that fails is not this page's problem: reporting
      // it would replace the day the reader is actually looking at with an
      // error about a day they already stepped past.
      if (!current()) return;
      setError(err.message || 'Could not reach the server.');
      setFailed({ what: { date, borough, isWeekend }, mode });
      setStatus('error');
    }
  }, []);

  // Arriving, or changing the day or borough, only asks for an answer the
  // server already has: it shows at once when there is one, and otherwise
  // the page waits for "Find events". 2026-11-06: "I would also love
  // if NYC Today didn't run until I told it to. Sometimes I accidentally
  // switch to the tab and it immediately starts a lookup." (It used to search
  // on arrival, with no button.)
  useEffect(() => {
    // Settle first, so holding an arrow through the days asks once.
    const timer = setTimeout(() => {
      search({ date: state.date, borough: state.borough, isWeekend: state.isWeekend }, 'peek');
    }, SEARCH_SETTLE_MS);
    return () => clearTimeout(timer);
  }, [state.date, state.borough, state.isWeekend, search]);

  const activeBbox = effectiveView === 'list' ? null : bbox;

  // Scoped to the picked borough before anything counts or draws them, so the
  // chips, the total, the map and the list all agree on where they are.
  const boroughLabel = useMemo(() => {
    if ((registry.boroughs || []).length < 2) return '';
    return registry.boroughs.find((b) => b.key === state.borough)?.label || '';
  }, [registry.boroughs, state.borough]);
  const placedEvents = useMemo(
    () => withPins(inBorough(events, boroughLabel), foundPins),
    [events, boroughLabel, foundPins],
  );

  const visible = useMemo(() => {
    const filtered = filterEvents(placedEvents, {
      ...state, bbox: activeBbox, zipsForSelection: zipsForSelected, disabledSources,
    });
    return visibleEvents(filtered, { sort });
  }, [placedEvents, state, activeBbox, zipsForSelected, disabledSources, sort]);

  // What each control shows before it is clicked. Recomputed with the events
  // and the filters, which is cheap — a few passes over at most a few hundred
  // rows already in memory — and is what lets the controls be honest about
  // what they would do.
  const facets = useMemo(() => facetCounts(
    placedEvents,
    { ...state, bbox: activeBbox, zipsForSelection: zipsForSelected, disabledSources },
    { neighborhoodKeys: allNeighborhoods.map((n) => n.key) },
  ), [placedEvents, state, activeBbox, zipsForSelected, disabledSources, allNeighborhoods]);
  // The neighborhoods this search found anything in, whatever else is set. Where shows a
  // chip for these only. Not the live counts: by those, tapping Music took away every
  // neighborhood without music, the row reflowed, and everything under it moved.
  const placed = useMemo(() => new Set(
    filterEvents(placedEvents, { disabledSources }).flatMap((e) => e.neighborhood_keys || []),
  ), [placedEvents, disabledSources]);

  // The address follows the filters, the view and the open pin, so a reload
  // or a shared link opens the same screen (urlState.js). Replaced, not
  // pushed: Back leaves the page rather than stepping through filters.
  const wantedSearch = useRef(null);
  useEffect(() => {
    let current = '';
    try { current = window.location.search; } catch { /* nothing to keep */ }
    wantedSearch.current = toSearch({
      state, sort, view: effectiveView, bbox: activeBbox, filterByBounds, muted: disabledSources, open: openKey,
    }, { current, defaultBorough });
    replaceSearch(wantedSearch.current);
  }, [state, sort, effectiveView, activeBbox, filterByBounds, disabledSources, openKey, defaultBorough]);

  // A sheet closing takes its history entry back out (useBackCloses), which
  // lands on the entry from before it opened: put this page's address back.
  // Only while the address is still this page's (Back may have left it).
  useEffect(() => {
    let path = '';
    try { path = window.location.pathname; } catch { return undefined; }
    let timer = 0;
    const onPop = () => {
      clearTimeout(timer);
      timer = setTimeout(() => {
        if (window.location.pathname === path && wantedSearch.current !== null) replaceSearch(wantedSearch.current);
      }, 0);
    };
    window.addEventListener('popstate', onPop);
    return () => { window.removeEventListener('popstate', onPop); clearTimeout(timer); };
  }, []);

  // A link that named an open event opens it once its day's results are in.
  const linkOpen = useRef(restored.view === 'map' || restored.view === 'split' ? restored.open : '');
  useEffect(() => {
    if (!linkOpen.current || status !== 'ready') return;
    const key = linkOpen.current;
    linkOpen.current = '';
    const hit = visible.find((e) => e.event_key === key);
    if (!hit) { setOpenKey(''); return; }
    const at = pointOf(hit);
    const here = at ? visible.filter((e) => {
      const p = pointOf(e);
      return p && p[0] === at[0] && p[1] === at[1];
    }) : [hit];
    setPlaceUsed(true);
    setPicked(here);
  }, [status, visible]);

  const chooseView = (next) => {
    if (!next || next === effectiveView) return;
    if (next === 'map' || next === 'split') setMapUsed(true);
    if (next === 'list') {
      setPicked(null);
      setOpenKey('');
      setHoveredPlaceId(null);
      setBbox(null);
      setPendingBounds(null);
      setFilterByBounds(false);
    }
    setView(next);
  };

  const pickPlace = useCallback((list) => {
    setPlaceUsed(true);
    setPicked(list);
    setOpenKey(list[0]?.event_key || '');
  }, []);

  const closePlace = () => { setPicked(null); setOpenKey(''); };

  const handleBoundsChange = useCallback((raw) => {
    const next = roundBounds(raw);
    if (!next) return;
    if (filterByBounds) {
      setBbox(next);
      setPendingBounds(null);
    } else {
      setPendingBounds(next);
    }
  }, [filterByBounds]);

  const toggleFilterByBounds = useCallback(() => {
    const next = !filterByBounds;
    setFilterByBounds(next);
    if (next && pendingBounds) {
      setBbox(pendingBounds);
      setPendingBounds(null);
    }
  }, [filterByBounds, pendingBounds]);

  const searchArea = useCallback((bounds) => {
    const next = roundBounds(bounds);
    if (!next) return;
    setBbox(next);
    setPendingBounds(null);
  }, []);

  const activePlaceId = useMemo(
    () => (picked?.length ? placeIdOf(picked[0]) : null),
    [picked],
  );
  const activeEventKeys = useMemo(
    () => new Set((picked || []).map((e) => e.event_key).filter(Boolean)),
    [picked],
  );
  const highlightedPlaceId = hoveredPlaceId || activePlaceId;

  // Back on the app after midnight: a day that has passed since it was last looked at moves on to today,
  // which only asks for a saved answer (the effect above). A day already past when it was chosen stays,
  // and so does a weekend, whose answer covers all of it. Only on coming back, so an evening's list is
  // never swapped while it is being read at midnight.
  const lastSeen = useRef(todayIso());
  const onReturn = useEffectEvent(() => {
    const today = todayIso();
    const before = lastSeen.current;
    lastSeen.current = today;
    if (state.isWeekend || state.date < before || state.date >= today) return;
    closePlace();
    setState((s) => ({ ...s, date: today }));
  });
  useEffect(() => {
    const back = () => { if (document.visibilityState === 'visible') onReturn(); };
    document.addEventListener('visibilitychange', back);
    return () => document.removeEventListener('visibilitychange', back);
  }, []);

  // The Filters sheet: the page's own filter and counts over a draft, so its
  // "Show N" is the number the list will have once it is applied.
  const withZips = useCallback((draft) => {
    const zips = new Set();
    for (const n of allNeighborhoods) {
      if (draft.neighborhoods.has(n.key)) for (const z of n.zips || []) zips.add(z);
    }
    return { ...state, ...draft, bbox: activeBbox, zipsForSelection: [...zips] };
  }, [allNeighborhoods, state, activeBbox]);
  const countFor = useCallback((draft) => filterEvents(placedEvents, withZips(draft)).length, [placedEvents, withZips]);
  const facetsFor = useCallback((draft) => facetCounts(placedEvents, withZips(draft),
    { neighborhoodKeys: allNeighborhoods.map((n) => n.key) }), [placedEvents, withZips, allNeighborhoods]);
  const sources = useMemo(() => (data ? sourceRows(placedEvents, data.sources) : []), [placedEvents, data]);
  const filterCount = activeFilterSummary({ ...state, query: '', bbox: activeBbox, disabledSources }, {}).length;

  const openFilters = async () => {
    const { draftFrom } = await import('./components/FilterSheet.jsx');
    setFiltersUsed(true);
    setFilterDraft(draftFrom(state, disabledSources));
  };

  const applyFilters = (draft) => {
    const { disabledSources: muted, ...rest } = draft;
    setState((s) => ({ ...s, ...rest }));
    setDisabledSources(new Set(muted));
    setFilterDraft(null);
  };

  // What the search is actually covering, from the registry rather than a
  // hardcoded borough name.
  const scopeLabel = useMemo(() => {
    const enabled = (registry.boroughs || []).filter((b) => b.enabled);
    const current = enabled.find((b) => b.key === state.borough);
    if (current) return current.label;
    if (enabled.length === 1) return enabled[0].label;
    // Empty while the registry is still loading. Naming a fallback here put
    // "Searching the city…" on screen for a moment and then replaced it with
    // "Searching Brooklyn…", which reads as the app changing its mind.
    return '';
  }, [registry.boroughs, state.borough]);

  const clearFilters = () => {
    setState((s) => ({
      ...s,
      query: '',
      categories: new Set(),
      neighborhoods: new Set(),
      zips: new Set(),
      times: new Set(),
      freeOnly: false, paidOnly: false, outdoorOnly: false, indoorOnly: false,
    }));
    setBbox(null);
    setPendingBounds(null);
    setFilterByBounds(false);
  };

  const toggleSource = (source) => {
    setDisabledSources((current) => {
      const next = new Set(current);
      if (next.has(source)) next.delete(source); else next.add(source);
      return next;
    });
  };

  const clearFilter = (key) => {
    if (key === 'sources') { setDisabledSources(new Set()); return; }
    if (key === 'bbox') { setBbox(null); setPendingBounds(null); return; }
    const clears = {
      query: { query: '' },
      // 'all' was the dropdown's do-nothing row; the chips use an empty set.
      cats: { categories: new Set() },
      nbhds: { neighborhoods: new Set(), zips: new Set() },
      zips: { zips: new Set() },
      times: { times: new Set() },
      free: { freeOnly: false },
      paid: { paidOnly: false },
      outdoor: { outdoorOnly: false },
      indoor: { indoorOnly: false },
    };
    if (clears[key]) setState((s) => ({ ...s, ...clears[key] }));
  };

  const refreshSaved = useCallback(async () => {
    try {
      const payload = await api.fetchSaved();
      const events = payload.events || [];
      setSavedEvents(events);
      setSavedKeys(new Set(events.map((e) => e.event_key)));
    } catch {
      /* Saving is a convenience. Losing it must not disturb the search. */
    } finally {
      setSavedLoaded(true);
    }
  }, []);

  useEffect(() => { refreshSaved(); }, [refreshSaved]);

  const refreshFollows = useCallback(async () => {
    try {
      setFollowData(await api.fetchFollows());
    } catch {
      setFollowData({ follows: [], shows: [] });     /* a convenience, like saving */
    }
  }, []);

  useBackOnline(() => {
    refreshSaved();
    refreshFollows();
    // Only what the pickers offer: the borough chosen stays.
    api.fetchBoroughs()
      .then((payload) => setRegistry({ boroughs: (payload.boroughs || []).filter((b) => b.enabled) }))
      .catch(() => { /* the ones already offered stay */ });
  });
  useEffect(() => {
    let live = true;
    api.fetchFollows()
      .then((d) => { if (live) setFollowData(d); })
      .catch(() => { if (live) setFollowData({ follows: [], shows: [] }); });
    return () => { live = false; };
  }, []);

  const toggleFollowing = () => setShowFollowing((open) => {
    const next = !open;
    try {
      const params = new URLSearchParams(window.location.search);
      if (next) params.set('following', '1'); else params.delete('following');
      const query = params.toString();
      window.history.replaceState(window.history.state, '', `${window.location.pathname}${query ? `?${query}` : ''}`);
    } catch { /* the list still opens */ }
    return next;
  });

  /** Follow, said with Undo; the list redraws from the server's answer. */
  const doFollow = async (kind, name, event) => {
    setFollowBusy(true);
    try {
      const r = await api.follow(kind, name, event);
      await refreshFollows();
      const made = r?.follow;
      setToast(r?.created === false ? `Already following ${name}` : `Following ${name}`);
      setUndo(made && r?.created ? () => async () => { await api.unfollow(made.id); await refreshFollows(); } : null);
    } catch (err) {
      say(err.message || `Could not follow ${name}`);
    } finally {
      setFollowBusy(false);
    }
  };

  const doUnfollow = async (row) => {
    setFollowBusy(true);
    // Shown gone at once; put back if the server says no.
    setFollowData((d) => d && { ...d, follows: (d.follows || []).filter((f) => f.id !== row.id),
      shows: (d.shows || []).filter((sh) => sh.follow_id !== row.id) });
    try {
      const r = await api.unfollow(row.id);
      setToast(`Unfollowed ${row.name}`);
      // Put back as it was (its shows and the dates it has seen), not followed
      // again from scratch, which would be quiet for a rotation.
      const token = r?.undo;
      setUndo(() => async () => {
        if (token) await api.restoreFollow(token);
        else await api.follow(row.kind, row.name);
        await refreshFollows();
      });
    } catch (err) {
      say(err.message || `Could not unfollow ${row.name}`);
    } finally {
      await refreshFollows();
      setFollowBusy(false);
    }
  };

  const importLidarr = async () => {
    setImporting(true);
    try {
      const r = await api.importFromLidarr();
      await refreshFollows();
      setToast(r?.said || 'Imported from Lidarr');
      const ids = r?.added || [];
      setUndo(ids.length ? () => async () => { await api.undoLidarrImport(ids); await refreshFollows(); } : null);
    } catch (err) {
      say(err.message || 'Could not read Lidarr');
    } finally {
      setImporting(false);
    }
  };

  const runUndo = async () => {
    const fn = undo;
    setUndo(null);
    setToast('');
    if (!fn) return;
    try { await fn(); setToast('Undone'); } catch (err) { setToast(err.message || 'Could not undo that'); }
  };

  /**
   * Star or unstar one event.
   *
   * Optimistic: the star flips before the request lands, because a tap that
   * does nothing for 300ms reads as a tap that missed. On failure it flips
   * back and says so, which is the only honest way to be optimistic.
   */
  const toggleSaved = async (event) => {
    // The server stamps `event_key` on every result and on every saved row, so
    // the browser never derives it. A second implementation of that hash would
    // fail by silently never matching, which looks exactly like "saving is
    // broken" and is much harder to see.
    const key = event.event_key;
    if (!key) { say('This event cannot be saved'); return; }
    const wasSaved = savedKeys.has(key);
    // What was kept, not the listing on screen: Undo puts back the same words and status.
    const kept = savedEvents.find((e) => e.event_key === key) || event;
    setSavedKeys((keys) => {
      const next = new Set(keys);
      if (wasSaved) next.delete(key); else next.add(key);
      return next;
    });
    try {
      if (wasSaved) {
        await api.unsaveEvent(key);
        // It may not be in the results on screen, where its star could save it again.
        say(`Removed ${event.title} from saved`, async () => { await api.saveEvent(kept); await refreshSaved(); });
      } else await api.saveEvent(event);
      await refreshSaved();
    } catch (err) {
      setSavedKeys((keys) => {
        const next = new Set(keys);
        if (wasSaved) next.add(key); else next.delete(key);
        return next;
      });
      say(err.message || 'Could not save that');
    }
  };

  /** Swap the neighborhood selection for exactly one, from the empty state. */
  const pickNeighborhood = (key) => {
    setState((s) => ({ ...s, neighborhoods: new Set([key]), zips: new Set() }));
  };

  const addToCalendar = (event) => {
    if (!event?._event_date) { say('No date on this event to add'); return; }

    openCalendarFile({ ...event, date: event._event_date });
    say('Opening in your calendar');
  };

  const saveDigest = async () => {
    setSavingDigest(true);
    try {
      await api.saveDigest({
        neighborhood: data?.neighborhood || '',
        date: state.date,
        events: visible,
        summary: data?.summary || '',
      });
      say('Digest saved');
    } catch (err) {
      say(err.message || 'Could not save the digest');
    } finally {
      setSavingDigest(false);
    }
  };

  return (
    <div className="city-root">
      <PullToRefresh onRefresh={() => Promise.all([
        search({ date: state.date, borough: state.borough, isWeekend: state.isWeekend }, 'refresh'), refreshSaved()])} />
      <div className="controls-bar">
        <Controls
          state={state}
          setState={setState}
          boroughs={registry.boroughs}
          placesPending={!registryLoaded}
          neighborhoods={neighborhoodsFor(state.borough)}
          facets={facets}
          placed={placed}
          total={events.length}
          shown={visible.length}
          onClear={clearFilters}
          loading={status === 'loading'}
          hasBbox={Boolean(activeBbox)}
        />
      </div>

      {/* Not <main>: the shell's <main> already holds every section, and a
          second one inside it is two "main" landmarks (axe). */}
      <div className="city-main">
        {/* Try again asks as the failed request did: after a look for a saved answer it never starts a search. */}
        {error && (
          <div className="error-box" role="alert">
            <p>{error}</p>
            {failed && <button type="button" className="btn" onClick={() => search(failed.what, failed.mode)}>Try again</button>}
          </div>
        )}

        {/* Saved events, behind a toggle rather than a route.
            The star would otherwise be write-only — a thing you can do and
            never see the result of, which is the shape of a feature people
            stop using. Behind a disclosure because on any given visit you are
            here for tonight, not for the list. */}
        {/* Always here, so its height never changes as the saved list loads:
            a placeholder first, then the count, or a quiet line when there is
            nothing saved. */}
        {!savedLoaded && <div className="saved-strip" aria-hidden="true"><span className="saved-toggle is-pending">&nbsp;</span></div>}
        {savedLoaded && savedEvents.length === 0 && (
          <div className="saved-strip"><p className="saved-none">☆ Nothing saved yet</p></div>
        )}
        {savedEvents.length > 0 && (
          <div className="saved-strip">
            <button
              type="button"
              className={`saved-toggle${showSaved ? ' open' : ''}`}
              aria-expanded={showSaved}
              onClick={() => setShowSaved((open) => !open)}
            >
              ★ {savedEvents.length} saved
              <span aria-hidden="true">{showSaved ? ' ▾' : ' ▸'}</span>
            </button>

            {showSaved && (
              <ul className="saved-list">
                {savedEvents.map((event) => (
                  <li key={event.event_key} className={event.past ? 'past' : ''}>
                    <button
                      type="button"
                      className="save-star on"
                      title="Remove from saved"
                      onClick={() => toggleSaved(event)}
                    >
                      <span aria-hidden="true">★</span>
                      <span className="visually-hidden">
                        Remove {event.title} from saved
                      </span>
                    </button>
                    <span className="saved-when">
                      {event.past ? 'was ' : ''}{dayDate(event._event_date)}
                    </span>
                    {event.url ? (
                      <a href={event.url} target="_blank" rel="noopener noreferrer">
                        {event.title}
                      </a>
                    ) : (
                      <span>{event.title}</span>
                    )}
                    {event.venue && <span className="saved-venue">{event.venue}</span>}
                    <SavedStatus event={event} />
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}

        <FollowingStrip
          data={followData}
          open={showFollowing}
          onToggle={toggleFollowing}
          onUnfollow={doUnfollow}
          onImport={importLidarr}
          importing={importing}
          busy={followBusy}
        />

        {status === 'peeking' && (
          <div className="loading-state">
            <h2 className="loading-title">Checking for saved results…</h2>
          </div>
        )}

        {status === 'idle' && (
          <div className="loading-state">
            <h2 className="loading-title">{scopeLabel ? `Nothing searched yet for ${scopeLabel}` : 'Nothing searched yet'}</h2>
            <p>A search asks about a dozen sources and takes a little while.</p>
            <button type="button" className="btn btn-primary" onClick={() => search(
              { date: state.date, borough: state.borough, isWeekend: state.isWeekend }, 'find')}>
              Find events
            </button>
          </div>
        )}

        {status === 'loading' && (
          <div className="loading-state">
            <div className="spinner" aria-hidden="true" />
            <h2 className="loading-title">{scopeLabel ? `Searching ${scopeLabel}…` : 'Searching…'}</h2>
            <p>{loadingMessage}</p>
          </div>
        )}

        {status === 'ready' && data && (
          <div className="view-row">
            <FilterChips
              className="city-view-switch"
              label="View"
              value={effectiveView}
              onChange={chooseView}
              options={isDesktop
                ? [{ id: 'list', label: 'List' }, { id: 'split', label: 'Split' }, { id: 'map', label: 'Map' }]
                : [{ id: 'list', label: 'List' }, { id: 'map', label: 'Map' }]}
            />
            <button type="button" className={`chip filters-button${filterCount ? ' on' : ''}`}
              aria-haspopup="dialog" onClick={openFilters}>
              <span className="chip-label">Filters</span>
              {filterCount > 0 && <span className="chip-count">{filterCount}</span>}
            </button>
          </div>
        )}

        {status === 'ready' && data && (
          <div className={`city-split${effectiveView === 'map' ? ' is-map' : ''}${effectiveView === 'split' ? ' is-split' : ''}`}>
          <Results
            data={data}
            title={scopeLabel ? `${scopeLabel}, NY` : data.neighborhood}
            events={placedEvents}
            visible={visible}
            filters={{ ...state, bbox: activeBbox }}
            facets={facets}
            neighborhoodLabels={neighborhoodLabels}
            onPickNeighborhood={pickNeighborhood}
            sort={sort}
            onSort={setSort}
            disabledSources={disabledSources}
            onToggleSource={toggleSource}
            onClearFilter={clearFilter}
            onAddToCalendar={addToCalendar}
            onSaveDigest={saveDigest}
            savingDigest={savingDigest}
            savedKeys={savedKeys}
            onToggleSaved={toggleSaved}
            onFollow={(ev) => { setSheetUsed(true); setFollowFor(ev); }}
            onRefresh={() => search({ date: state.date, borough: state.borough, isWeekend: state.isWeekend }, 'refresh')}
            onHoverPlace={(effectiveView === 'map' || effectiveView === 'split') && finePointer ? setHoveredPlaceId : undefined}
            activePlaceId={activePlaceId}
            activeEventKeys={activeEventKeys}
          />
          {(effectiveView === 'map' || effectiveView === 'split') && mapUsed && (
            <Suspense fallback={<div className="city-map-wrap" data-fallback=""><div className="city-map" aria-hidden="true" /></div>}>
              <CityMap
                events={visible}
                found={foundPins}
                onFoundPins={mergeFoundPins}
                onPick={pickPlace}
                me={me}
                onMe={setMe}
                highlightedPlaceId={highlightedPlaceId}
                filterByBounds={filterByBounds}
                onToggleFilterByBounds={toggleFilterByBounds}
                pendingBounds={pendingBounds}
                onSearchArea={searchArea}
                onBoundsChange={handleBoundsChange}
                bounds={activeBbox}
              />
            </Suspense>
          )}
          </div>
        )}
      </div>

      {(followFor || sheetUsed) && (
        <Suspense fallback={null}>
          <FollowSheet
            event={followFor}
            follows={followData?.follows}
            onFollow={doFollow}
            onUnfollow={doUnfollow}
            onClose={() => setFollowFor(null)}
            busy={followBusy}
          />
        </Suspense>
      )}

      {placeUsed && (
        <Suspense fallback={null}>
          <PlaceSheet
            events={picked}
            me={me}
            onClose={closePlace}
            savedKeys={savedKeys}
            onToggleSaved={toggleSaved}
            onAddToCalendar={addToCalendar}
            onFollow={(ev) => { closePlace(); setSheetUsed(true); setFollowFor(ev); }}
          />
        </Suspense>
      )}

      {filtersUsed && (
        <Suspense fallback={null}>
          <FilterSheet
            open={Boolean(filterDraft)}
            initial={filterDraft}
            neighborhoods={neighborhoodsFor(state.borough)}
            sources={sources}
            countFor={countFor}
            facetsFor={facetsFor}
            onApply={applyFilters}
            onClose={() => setFilterDraft(null)}
          />
        </Suspense>
      )}

      {toast && (
        <div className="toast show" role="status">
          {toast}
          {undo && <button type="button" className="toast-undo" onClick={runUndo}>Undo</button>}
        </div>
      )}
    </div>
  );
}
