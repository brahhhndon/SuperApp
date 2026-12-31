import { Fragment, lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useLocation } from 'react-router';
import { getActiveTrip, trip as api } from '../../shared/api.js';
import Icon from '../../shared/Icon.jsx';
import SectionTabs from '../../shared/SectionTabs.jsx';
import ArrangeButton from '../../shared/ArrangeButton.jsx';
import { useArrangement } from '../../shared/arrange.js';
import {
  ago, bookingProgress, changesLabel, countdown, forgetTrip, initialDay, initialTab, isStale, nothingChanged,
  nowAndNext, plainLabel, recallPlaces, recallPlan, rememberPlaces, rememberPlan, TABS, tripActive, tripKey,
  tripRange, tripTabs, zonedNow,
} from './lib.js';
import { EditContext } from './editing.js';
import { useNow } from '../../shared/store/clock.js';
import { setLiveTrip } from '../../shared/store/live.js';
import { useBackOnline } from '../../shared/store/status.js';
import { usePullToRefresh } from './pull.js';
import { FxContext } from './money.js';
import { fromPlan, TripConfigContext } from './tripConfig.js';
import { PlaceContext } from './places.js';
import PushCard from './PushCard.jsx';
import MenuCard from './MenuCard.jsx';
import { BookingProgress, Crawls, Muertos, WorthBooking } from './Guide.jsx';
import { OfflineCard } from './Offline.jsx';
import PlaceSheet from './PlaceSheet.jsx';
import Bookings from './Bookings.jsx';
import { isPartner, viewerStorage } from '../../shared/viewer.js';
import { Events, HoursCheck } from './Research.jsx';
import { PlanDays } from './Stop.jsx';
import { AroundMe, HomeCard, NowCard, Tonight } from './Now.jsx';
import { Booked, BookNext, PlanChecks, Reminders } from './ToDo.jsx';
import { CalendarCard, DirectionsCard, GuideStatus, PesosCard, Setup, SyncBanner } from './Setup.jsx';

// The explorer and the sheet are what a phone in the street opens most; the
// explorer arrives on its own so the plan opens without waiting for it.
const Explore = lazy(() => import('./Explore.jsx'));

/**
 * The trip section: a trip planned in Notion, read here and checked.
 *
 * **Notion is the plan.** Nothing on this screen edits it — every row links
 * back to its page there, which is where changes are made. What this screen
 * adds is the two questions Notion cannot answer by itself: *what has to be
 * booked, and by when*, and *is each place actually open when the itinerary
 * says you will be there*.
 *
 * Ordered for the phone, which is where a trip is read: the two lists that
 * need action first, then the days. On a wide screen the two lists sit side
 * by side above the days.
 *
 * It syncs itself when the last sync is more than half an hour old, so an edit
 * made in Notion shows up without anyone pressing anything — and a failed sync
 * keeps the last good copy on screen with a banner saying so, rather than an
 * empty page that looks like an empty trip.
 */

const POLL_MS = 3000;
const CLOCK_MS = 60000;

/** A short line saying what just changed, with Undo where undoing makes sense. */
export function Notice({ notice, onDone }) {
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState({ notice: null, text: '' });   // a refused Undo, kept with the notice it was for
  const error = failed.notice === notice ? failed.text : '';
  useEffect(() => {
    if (!notice) return undefined;
    const timer = setTimeout(onDone, error ? 12000 : 8000);
    return () => clearTimeout(timer);
  }, [notice, onDone, error]);
  if (!notice) return null;
  // A refused Undo is said, and the notice stays: closing it would read as undone (review2 L3).
  const undo = async () => {
    setBusy(true);
    setFailed({ notice, text: '' });
    try {
      await notice.undo();
      onDone();
    } catch (err) {
      setFailed({ notice, text: err?.message || 'That could not be undone.' });
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="trip-notice" role="status">
      <span>{notice.message}</span>
      {notice.undo && (
        <button type="button" className="btn" disabled={busy} onClick={undo}>
          Undo
        </button>
      )}
      {error && <span role="alert" className="trip-error">{error}</span>}
    </div>
  );
}

const TAB_ITEMS = TABS.map((t) => ({ id: t.id, name: t.label }));
const MORE_ITEMS = [
  { id: 'offline', name: 'Offline copy' }, { id: 'stats', name: 'Counts' }, { id: 'hours', name: 'Hours to check' },
  { id: 'checks', name: 'Plan checks' }, { id: 'menu', name: 'Menu reader' }, { id: 'pesos', name: 'Pesos' },
  { id: 'directions', name: 'Directions' }, { id: 'push', name: 'Alerts on this phone' },
  { id: 'calendar', name: 'Phone & watch alerts' }, { id: 'guide', name: 'The guide in Notion' },
];

export default function TripApp() {
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [syncing, setSyncing] = useState(false);
  const [syncError, setSyncError] = useState('');
  const [runs, setRuns] = useState(null);
  const [starting, setStarting] = useState('');
  const [researchError, setResearchError] = useState('');
  const [offline, setOffline] = useState(null);
  const [report, setReport] = useState('');
  const [notice, setNotice] = useState(null);
  const [version, setVersion] = useState(0);
  const autoSynced = useRef(false);

  // The app's clock (corrected by the server's), moving every minute so
  // "now" and "next" move. Shared: no timer of the trip's own.
  const clockMs = useNow({ every: CLOCK_MS });
  const clock = useMemo(() => new Date(clockMs), [clockMs]);
  // On the trip's clock once the plan says which zone that is.
  const tripZone = data?.trip?.timezone;
  const { iso: todayIso, minute } = zonedNow(tripZone, clock);

  useEffect(() => {
    if (!data?.days?.length) return;
    if (!tripActive(data.trip, todayIso)) {
      setLiveTrip(null);
      return;
    }
    const { next } = nowAndNext(data.days, todayIso, minute);
    if (!next || next.starts == null) {
      setLiveTrip(null);
      return;
    }
    const baseMs = Math.floor(clockMs / 60_000) * 60_000;
    const place = next.places?.[0];
    setLiveTrip({
      kind: 'trip',
      title: next.name,
      starts_at: new Date(baseMs + (next.starts - minute) * 60_000).toISOString(),
      detail: [next.time, plainLabel(place?.neighborhood || place?.zone)].filter(Boolean).join(' · '),
      href: '/trip#plan',
    });
  }, [data?.days, data?.trip, todayIso, minute, clockMs]);

  // Whether this screen is still drawn: a plan that arrives after it went (the trip was changed under it) is not drawn.
  const alive = useRef(true);
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);

  // Only the newest read is drawn: a slow one, asked before an edit, put the plan back as it was.
  const reading = useRef(0);
  const load = useCallback(async () => {
    const mine = ++reading.current;
    // The trip this request is for, taken as it goes out: its answer is kept as THAT trip's offline copy, whichever
    // trip is on screen when it arrives (review M1: Mexico City's plan landed under Lisbon's key).
    const at = getActiveTrip();
    try {
      // The phone's date, not the server's: in Mexico City at 11pm the server
      // in New York is already on tomorrow.
      const zoneHint = recallPlan(undefined, at)?.plan?.trip?.timezone;
      const plan = await api.get('/plan', { params: { today: zonedNow(zoneHint).iso } });
      if (alive.current && mine === reading.current) {
        setData(plan);
        setOffline(null);
        setError('');
      }
      if (plan?.synced) rememberPlan(plan, undefined, at);
    } catch (err) {
      // The server answered, and there is no such trip for this person: no lost signal, so no saved copy.
      const gone = err?.status === 404 && at && !at.isDefault;
      if (gone) forgetTrip(undefined, at);
      if (!alive.current || mine !== reading.current) return;
      if (gone) {
        setData(null);
        setOffline(null);
        setError('This trip isn’t here any more.');
        return;
      }
      const kept = recallPlan(undefined, at);
      if (kept?.plan) {
        setData(kept.plan);
        setOffline(kept.saved);
        setError('');
      } else {
        setError(err.message || 'Could not load the trip.');
      }
    }
  }, []);

  // `quiet`: the automatic check on opening. Finding nothing new it says
  // nothing — "Already up to date" on every open pushed the page down (a
  // 0.05 layout shift) to report that nothing happened.
  const runSync = useCallback(async ({ quiet = false } = {}) => {
    setSyncing(true);
    setSyncError('');
    setReport('');
    let same = false;
    try {
      const result = await api.post('/sync');
      same = nothingChanged(result?.last_success?.changes);
      if (!(quiet && same)) setReport(changesLabel(result?.last_success?.changes));
      // Nothing new in Notion: the check on opening keeps the plan it has just drawn and updates only when it was
      // last checked. A Refresh he asked for reads the plan again all the same: this phone's copy may be older
      // than the server's (an earlier sync, an edit made elsewhere), and "up to date" must be true of it.
      if (same) setData((prev) => (prev ? { ...prev, sync: result } : prev));
    } catch (err) {
      setSyncError(err.message || 'The sync failed.');
    } finally {
      setSyncing(false);
      if (!same || !quiet) await load();
    }
  }, [load]);

  // One edit: send it, refresh from Notion, say what changed. `undo` receives
  // what the edit returned (a created stop's id, say) and reverses it. An answer
  // of `undo: null` is the server's word that it cannot be: said, not offered.
  const act = useCallback(async (send, message, undo) => {
    const result = await send();
    await load();
    setVersion((v) => v + 1);
    const cannot = Boolean(undo) && result?.undo === null;
    setNotice({
      message: cannot ? `${message}. This one can only be undone in Notion.` : message,
      undo: undo && !cannot ? async () => { await undo(result); await load(); setVersion((v) => v + 1); } : null,
    });
    return result;
  }, [load]);

  // Pull down from the top to refresh from Notion; never while one is running.
  const { pull, ready } = usePullToRefresh(runSync, { enabled: Boolean(data?.configured && data?.synced) && !syncing });

  const setCalendar = useCallback(async (on) => {
    await api.post('/calendar', { enabled: on });
    await load();
  }, [load]);

  useEffect(() => { load(); }, [load]);
  const [backs, setBacks] = useState(0);                        // times the network came back: the forecast and the rate are read again
  useBackOnline(() => { load(); setBacks((n) => n + 1); });
  // Back on the app: the plan is read again, as Today is. An edit on the other phone, or the
  // morning's sync, was not seen until the app was closed and opened (review, Dec 24 2026).
  useEffect(() => {
    const again = () => { if (document.visibilityState === 'visible') load(); };
    document.addEventListener('visibilitychange', again);
    return () => document.removeEventListener('visibilitychange', again);
  }, [load]);

  useEffect(() => { if (data?.research?.runs) setRuns(data.research.runs); }, [data]);

  const startResearch = useCallback(async (kind) => {
    setStarting(kind);
    setResearchError('');
    try {
      const run = await api.post(`/research/${kind}`);
      setRuns((current) => ({ ...(current || {}), [kind]: run }));
    } catch (err) {
      setResearchError(err.message || 'Research could not start.');
    } finally {
      setStarting('');
    }
  }, []);

  // While a run is going, ask how it is doing; when it finishes, reload the
  // plan so its findings appear. Polling stops by itself when nothing runs.
  const running = Boolean(runs && Object.values(runs).some((r) => r?.state === 'running'));
  useEffect(() => {
    if (!running) return undefined;
    const timer = setInterval(async () => {
      try {
        const next = (await api.get('/research')).runs;
        setRuns(next);
        if (!Object.values(next).some((r) => r?.state === 'running')) load();
      } catch {
        // A missed poll is retried by the next tick.
      }
    }, POLL_MS);
    return () => clearInterval(timer);
  }, [running, load]);

  // Once per visit: a stale or missing copy is refreshed on arrival — but not
  // from the copy kept for no signal, which would only fail.
  useEffect(() => {
    if (!data || autoSynced.current || !data.configured || offline) return;
    // With no network the plan came from the device's copy (phase 2.4); a
    // refresh now could only fail. It runs on the next open with a network.
    if (globalThis.navigator?.onLine === false) return;
    autoSynced.current = true;
    if (isStale(data.sync?.last_success?.finished_at)) runSync({ quiet: true });
  }, [data, runSync, offline]);

  const [tab, setTab] = useState(() => initialTab());
  // The tabs and the More tab's cards in your order, any you don't use hidden,
  // kept on this device (arrange.js). A hidden tab still opens from a link.
  // The trip's own money and map (tripConfig.js): the Pesos card is Euros on a Paris trip.
  const tripConfig = useMemo(() => fromPlan(data?.config), [data?.config]);
  const moreItems = useMemo(() => MORE_ITEMS.map((i) => (i.id === 'pesos' ? { ...i, name: tripConfig.word } : i)), [tripConfig]);
  const tabOrder = useArrangement('trip:tabs', TAB_ITEMS);
  const moreOrder = useArrangement('trip:more', moreItems);
  const [planView, setPlanView] = useState('days');
  // The day chosen on the strip, and the date it was chosen on: tomorrow the Plan opens on
  // tomorrow, not on the day last looked at (review, Dec 24 2026).
  const [picked, setPicked] = useState(() => {
    try { return JSON.parse(viewerStorage()?.getItem(tripKey('trip.day')) || 'null'); } catch { return null; }
  });
  const day = picked?.on === todayIso ? picked.day : null;
  const [places, setPlaces] = useState(null);
  const [placesError, setPlacesError] = useState('');
  const [placesOffline, setPlacesOffline] = useState(null);
  const [sheet, setSheet] = useState(null);
  // The place sheet mounts the first time a place opens, and the Drawer under
  // it (Base UI, 32 kB) loads then, not with the trip: on the screen's first
  // paint it cost 0.44 s of Lighthouse's largest paint (3.01 s → 3.45 s,
  // 2026-10-28). The sheet's own code stays in the trip's file: lazy, it took
  // parts.jsx, lib.js and money.js into a second file Trip waited on, 0.3 s
  // more. Kept mounted after, so it can slide away when closed.
  const [sheetUsed, setSheetUsed] = useState(false);
  const [weather, setWeather] = useState(null);
  const [fx, setFx] = useState(null);
  // The rate read in the trip's own money: its symbol and what it is shown as.
  // A trip whose money is the money it is read in (dollars in the US) has nothing to convert: no rate is passed on, so no
  // "$45 (≈US$45.00)" is written, and the card says why (review L1).
  const fxValue = useMemo(() => {
    if (!fx) return fx;
    const same = fx.source === 'Same currency' || (fx.base && fx.base === fx.quote);
    return { ...fx, symbol: tripConfig.symbol, quote: tripConfig.quote, same, rate: same ? null : fx.rate };
  }, [fx, tripConfig]);

  // Two small facts from outside Notion, kept on the server: the forecast
  // (three hours) and the peso (a day). A miss leaves the plan whole.
  useEffect(() => {
    if (!data?.synced) return undefined;
    let live = true;
    api.get('/weather').then((w) => { if (live && w?.days) setWeather(w); }).catch(() => {});
    api.get('/fx').then((f) => { if (live && f?.rate) setFx(f); }).catch(() => {});
    return () => { live = false; };
  }, [data?.synced, backs]);

  const chooseTab = useCallback((id) => {
    setTab(id);
    try { viewerStorage()?.setItem('trip.tab', id); } catch { /* convenience only */ }
    // React Router's entry state kept, not wiped (review, 2026-11-20): Shell's edge swipe reads its idx.
    try { globalThis.history?.replaceState(globalThis.history.state, '', `#${id}`); } catch { /* not in every browser */ }
    globalThis.scrollTo?.({ top: 0 });
  }, []);
  // A link to #explore from elsewhere, or Back, moves the tab too.
  useEffect(() => {
    const follow = () => {
      const id = String(globalThis.location?.hash || '').replace(/^#/, '');
      if (TABS.some((t) => t.id === id)) setTab(id);
    };
    globalThis.addEventListener('hashchange', follow);
    return () => globalThis.removeEventListener('hashchange', follow);
  }, []);
  // And a link inside the app: the router moves with pushState, which fires
  // no hashchange, so Needs-you's "Open the trip" (/trip#book) did nothing
  // while the trip was already open (Oct 25). The key changes on every
  // navigation, so the same link tapped again still lands.
  const location = useLocation();
  useEffect(() => {
    const id = String(location.hash || '').replace(/^#/, '');
    if (TABS.some((t) => t.id === id)) setTab(id);
  }, [location.key, location.hash]);
  const chooseDay = useCallback((iso) => {
    const next = { day: iso, on: todayIso };
    setPicked(next);
    try { viewerStorage()?.setItem(tripKey('trip.day'), JSON.stringify(next)); } catch { /* convenience only */ }
  }, [todayIso]);
  const goToDay = useCallback((iso) => {
    setSheet(null);
    setPlanView('days');
    chooseDay(iso);
    chooseTab('plan');
  }, [chooseDay, chooseTab]);

  // Every place, for the explorer and for any sheet: fetched the first time
  // either needs it, and again after an edit so a ♥ or a Skip shows at once.
  const wantPlaces = tab === 'explore' || places !== null;
  useEffect(() => {
    if (!wantPlaces || !data?.synced) return undefined;
    let live = true;
    const clock = zonedNow(data?.trip?.timezone);
    api.get('/places', { params: { date: clock.iso, minute: clock.minute } })
      .then((body) => {
        if (!live) return;
        const list = Array.isArray(body?.places) ? body.places : [];
        setPlaces(list);
        setPlacesError('');
        setPlacesOffline(null);
        rememberPlaces(list);
      })
      .catch((err) => {
        if (!live || places !== null) return;
        // No signal: the last list kept on this phone, said to be one.
        const kept = recallPlaces();
        if (kept) { setPlaces(kept.places); setPlacesOffline(kept.saved); return; }
        setPlacesError(err.message || 'Could not load the places.');
      });
    return () => { live = false; };
  }, [wantPlaces, version, data?.synced]); // eslint-disable-line react-hooks/exhaustive-deps

  // A place by id, from whatever has been sent: the explorer's list first
  // (it knows open-now), then the plan's own places.
  const index = useMemo(() => {
    const out = new Map();
    for (const p of Object.values(data?.guide?.place_index || {})) out.set(p.id, p);
    for (const d of data?.days || []) for (const s of d.stops) for (const p of s.places || []) out.set(p.id, p);
    for (const p of places || []) out.set(p.id, { ...out.get(p.id), ...p });
    return out;
  }, [data, places]);
  const lookup = useCallback((id) => index.get(id) || null, [index]);
  const openPlace = useCallback((place) => {
    const id = typeof place === 'string' ? place : place?.id;
    if (id) { setSheet({ id, fallback: typeof place === 'string' ? null : place }); setSheetUsed(true); }
  }, []);
  const closePlace = useCallback(() => setSheet(null), []);
  // The sheet reads the latest copy, so a save made from it shows in it.
  const sheetPlace = sheet ? { ...(sheet.fallback || {}), ...(index.get(sheet.id) || {}) } : null;

  const unchecked = useMemo(() => {
    if (!data?.days) return 0;
    return data.days.flatMap((d) => d.stops)
      .filter((s) => s.places.length && s.open.every((c) => c.status === 'unknown')).length;
  }, [data]);

  if (error) {
    return <div className="trip"><p className="trip-banner" role="alert">{error}</p></div>;
  }
  if (!data) {
    return <div className="trip"><p className="trip-dim">Loading the trip&hellip;</p></div>;
  }

  if (!data.configured) {
    return (
      <div className="trip">
        <header className="trip-head"><div><p className="trip-eyebrow">Trip</p><h1>No trip connected</h1></div></header>
        <Setup missing={data.missing} />
      </div>
    );
  }

  if (!data.synced) {
    return (
      <div className="trip">
        <header className="trip-head"><div><p className="trip-eyebrow">Trip</p><h1>Reading your trip</h1></div></header>
        <section className="trip-card trip-setup">
          <p>{syncing ? 'Reading the itinerary and places from Notion…' : 'Nothing has been read from Notion yet.'}</p>
          {(syncError || data.sync?.last_attempt?.error) && (
            <p className="trip-banner" role="alert">{syncError || data.sync.last_attempt.error}</p>
          )}
          <button type="button" className="btn btn-primary" onClick={runSync} disabled={syncing}>
            <Icon name="sync" /> {syncing ? 'Syncing…' : 'Sync from Notion'}
          </button>
        </section>
      </div>
    );
  }

  const { trip, counts, to_book: toBook, issues, plan_checks: planChecks, days, sync } = data;
  const available = data.research?.available;
  const events = data.events || [];
  const guide = data.guide || {};
  const late = toBook.filter((s) => s.booking.status === 'late').length;
  const active = tripActive(trip, todayIso);
  const datedDays = days.filter((d) => /^\d{4}-/.test(d.date));
  const chosenDay = day && datedDays.some((d) => d.date === day) ? day : initialDay(datedDays.map((d) => d.date), todayIso, null);
  // Notion's Trip days say which are Día de Muertos days; before that
  // database existed, a day with a Día de Muertos stop was one.
  const flagged = datedDays.filter((d) => d.muertos).map((d) => d.date);
  const muertosDays = new Set(flagged.length ? flagged
    : datedDays.filter((d) => d.stops.some((s) => /muertos/i.test(s.kind || ''))).map((d) => d.date));
  const progress = bookingProgress(days);
  // The Plan tab says what has to be done; a cancel-by every booking has is a
  // term, listed on Book (reminders.py says why).
  const tasks = (data.reminders || []).filter((r) => r.task !== false);
  const editValue = { act, reload: load, tripDays: datedDays.map((d) => d.date) };
  const placeValue = { open: openPlace, lookup, goToDay, days, todayIso };

  // A trip without Día de Muertos has no Muertos tab; a link or a phone's last tab that names it opens Plan.
  const shownTab = tripTabs(data.config, guide).some((t) => t.id === tab) ? tab : 'plan';

  const morePanels = {
    offline: <OfflineCard city={data?.trip?.name || 'the city'} timezone={data?.trip?.timezone} />,
    stats: (
      <>
        <dl className="trip-stats">
          <div className={late ? 'is-alert' : ''}>
            <dt>To book</dt>
            <dd>{counts.to_book}</dd>
            {late > 0 && <dd className="trip-stat-note">{late} past the usual window</dd>}
          </div>
          <div><dt>Booked</dt><dd>{counts.booked}</dd></div>
          <div className={counts.issues ? 'is-warn' : ''}><dt>Hours to check</dt><dd>{counts.issues}</dd></div>
          <div><dt>Places</dt><dd>{counts.places}</dd></div>
        </dl>
        {researchError && <p className="trip-banner" role="alert">{researchError}</p>}
      </>
    ),
    hours: (
      <HoursCheck
        issues={issues}
        unchecked={unchecked}
        run={runs?.hours}
        available={available}
        onStart={() => startResearch('hours')}
        starting={starting === 'hours'}
      />
    ),
    checks: <PlanChecks checks={planChecks} />,
    // The menu reader and research are hers too (the owner, 2026-11-14: "Let her use the AI budget wherever it is
    // applicable"). The calendar is his: it writes his Google Calendar, and the server refuses it to her
    // (server/tests/test_partner_screens.py).
    menu: <MenuCard />,
    pesos: <PesosCard fx={fx} />,
    directions: <DirectionsCard />,
    push: <PushCard />,
    calendar: isPartner() ? null : <CalendarCard calendar={data.calendar} onChange={setCalendar} />,
    guide: <GuideStatus guide={sync.last_success?.guide} />,
  };

  const tabBody = {
    plan: (
      <>
        {active && (
          <div className="trip-ground">
            <div className="trip-stack">
              <NowCard days={days} todayIso={todayIso} minute={minute} />
              <Reminders items={tasks} />
            </div>
            <AroundMe timeZone={tripZone} />
          </div>
        )}
        {!active && <Reminders items={tasks} />}
        <div className="trip-seg" role="group" aria-label="Plan view">
          <button type="button" className={`trip-seg-btn${planView === 'days' ? ' is-on' : ''}`}
            aria-pressed={planView === 'days'} onClick={() => setPlanView('days')}>Day by day</button>
          <button type="button" className={`trip-seg-btn${planView === 'crawls' ? ' is-on' : ''}`}
            aria-pressed={planView === 'crawls'} onClick={() => setPlanView('crawls')}>Crawls</button>
        </div>
        {planView === 'days' ? (
          <div className="trip-planwide">
            <PlanDays days={datedDays} day={chosenDay} todayIso={todayIso} minute={minute} onDay={chooseDay}
              muertosDays={muertosDays} weather={weather} />
            <Tonight day={datedDays.find((d) => d.date === chosenDay)} />
          </div>
        ) : <Crawls crawls={guide.crawls} />}
      </>
    ),
    explore: (
      <Suspense fallback={<p className="trip-dim" data-fallback="">Loading the places…</p>}>
        <Explore places={places} error={placesError} offline={placesOffline} todayIso={todayIso}
          tripDays={datedDays.map((d) => d.date)} onOpen={openPlace} />
      </Suspense>
    ),
    book: (
      <>
        <BookingProgress done={progress.done} total={progress.total} />
        <Reminders items={data.reminders} id="deadlines" title="Deadlines" />
        <BookNext items={toBook} />
        <Booked days={days} toBook={toBook} />
        <Bookings />
        <WorthBooking ids={guide.worth_booking} />
      </>
    ),
    muertos: (
      <>
        <Muertos entries={guide.muertos} todayIso={todayIso} onDay={goToDay} />
        <Events
          events={events}
          run={runs?.events}
          available={available}
          onStart={() => startResearch('events')}
          starting={starting === 'events'}
        />
      </>
    ),
    more: (
      <>
        {moreOrder.shown.map(({ id }) => <Fragment key={id}>{morePanels[id]}</Fragment>)}
        <ArrangeButton arrangement={moreOrder} title="Arrange More" label="The More tab's cards" />
      </>
    ),
  };


  return (
    <EditContext.Provider value={editValue}>
    <PlaceContext.Provider value={placeValue}>
    <TripConfigContext.Provider value={tripConfig}>
    <FxContext.Provider value={fxValue}>
    <div className={`trip${active ? ' is-active' : ''}`}>
      <div className="trip-pull" style={{ height: pull }} aria-hidden="true">
        {pull > 0 && <span className={`trip-pull-label${ready ? ' is-ready' : ''}`}>{ready ? 'Release to refresh' : 'Pull to refresh'}</span>}
      </div>
      <header className="trip-head">
        <div>
          <p className="trip-eyebrow">{countdown(trip, data.today)}</p>
          <h1>{trip.name}</h1>
          <p className="trip-sub">{tripRange(trip)} · {counts.stops} stops · {counts.places} places</p>
        </div>
        <div className="trip-sync">
          <span className="trip-meta">
            {syncing ? 'Syncing…' : `Synced ${ago(sync.last_success?.finished_at)}`}
          </span>
          <button type="button" className="btn" onClick={runSync} disabled={syncing}
            aria-label="Refresh from Notion">
            <Icon name="sync" /> {syncing ? 'Refreshing…' : 'Refresh'}
          </button>
        </div>
      </header>

      <HomeCard stay={trip.stay} />

      {/* The shared tabs (SectionTabs.jsx) since 2026-11-06, pinned under the
          app's bar: the same geometry as every section's, at the column's width. */}
      <SectionTabs label="Trip" className="trip-tabs" current={shownTab} onChoose={chooseTab}
        tabs={tripTabs(data.config, guide).filter((t) => !tabOrder.all.find((a) => a.id === t.id)?.hidden || t.id === shownTab)
          .sort((a, b) => tabOrder.all.findIndex((x) => x.id === a.id) - tabOrder.all.findIndex((x) => x.id === b.id))
          .map((t) => ({ id: t.id, label: t.label, count: t.id === 'book' ? counts.to_book : 0 }))} />

      {offline && (
        <p className="trip-banner" role="status">
          <strong>No connection.</strong> Showing the copy saved on this phone {ago(offline)}.
        </p>
      )}
      {syncError && <p className="trip-banner" role="alert">{syncError}</p>}
      {report && !syncError && <p className="trip-report" role="status">{report}</p>}
      <SyncBanner sync={sync} />

      <div className="trip-tabpanel" aria-label={TABS.find((t) => t.id === shownTab)?.label}>
        {tabBody[shownTab]}
      </div>
      <ArrangeButton arrangement={tabOrder} title="Arrange the trip's tabs" label="The trip's tabs" />
      {sheetUsed && (
        <Suspense fallback={null}>
          <PlaceSheet place={sheetPlace} onClose={closePlace} />
        </Suspense>
      )}
      <Notice notice={notice} onDone={() => setNotice(null)} />
    </div>
    </FxContext.Provider>
    </TripConfigContext.Provider>
    </PlaceContext.Provider>
    </EditContext.Provider>
  );
}
