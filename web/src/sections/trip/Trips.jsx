import { Suspense, lazy, useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router';
import { setActiveTrip, trip as api } from '../../shared/api.js';
import { useBackOnline } from '../../shared/store/status.js';
import { isPartner } from '../../shared/viewer.js';
import { dayDate } from '../../shared/time.js';
import TripApp, { Notice } from './App.jsx';
import { recallNoTrips, recallTrips, rememberNoTrips, rememberTrips, zonedNow } from './lib.js';
import { SetupStatus } from './SetupStatus.jsx';
import { Fold } from './parts.jsx';

/**
 * More than one trip (the owner, 2026-11-11: "The Trip app is still only focused on
 * Mexico City, which is in the past. How can I create a new trip and minimize Mexico City
 * from the main view? I'd love to have a history of trips, but I don't need to be
 * overwhelmed with the past.").
 *
 * The screen the shell opens at /trip. The trips are Notion's Travel Plans rows, listed by
 * GET /trips with which is current (the one pinned, else one in progress, else the next to
 * start). That trip is the screen as it always was (App.jsx); a trip that has ended is never
 * current by itself, so it leaves the main view and waits in "Past trips", folded, three at a
 * time. Opening any trip is `?trip=<id>`, so Back and a link both work, and every request the
 * screen makes then carries that trip (api.js `setActiveTrip`).
 *
 * A trip is made here (New trip: a place and two dates, NewTrip.jsx) and changed here (EditTrip.jsx), both the
 * owner's; the app builds its Notion page in the background and the list shows it "Setting up" meanwhile, with
 * Try again and the trash if a step stopped. A trip with no Itinerary and Places databases yet is an idea:
 * listed with its dates and a way into Notion, but there is no plan to open. On a server with no trips list at all (a 404:
 * an older server, the demo copy) the screen is the one it always was. With no answer from /trips the screen shows the
 * trips as last saved on this device (and offers nothing to change), or, with none saved, says so and offers Try again: it
 * never opens Mexico City in place of the trip it cannot find (review H2, 2026-11-11).
 */

// The two sheets load when they are first opened, not with the trip: the sheet's own code (Base UI's drawer) cost
// the first paint, as the place sheet's did (App.jsx).
const NewTrip = lazy(() => import('./NewTrip.jsx'));
const EditTrip = lazy(() => import('./EditTrip.jsx'));

const SHOWN = 3;
const NO_TRIPS = { trips: [], current: null, pinned: false };

const when = (t) => {
  if (t.state === 'now') return 'On now';
  if (t.state === 'soon') {
    if (t.days_until === 1) return 'Tomorrow';
    return t.days_until > 1 ? `In ${t.days_until} days` : '';
  }
  return '';
};

export const rangeOf = (t, today) => {
  if (!t.start) return 'Dates not set';
  return !t.end || t.end === t.start ? dayDate(t.start, today) : `${dayDate(t.start, today)} – ${dayDate(t.end, today)}`;
};

const notes = (t) => [when(t), t.kind === 'idea' ? 'No plan yet' : '', t.gone ? 'No longer in Notion' : ''].filter(Boolean).join(' · ');

function TripRow({ trip, today, onRetry, onTrash }) {
  const extra = notes(trip);
  // Being made, or stopped part way: not a plan to open yet, so a status and what to do, not a link.
  if (trip.setup && trip.setup.state !== 'done') {
    return (
      <li className="trip-trips-row is-making">
        <span className="trip-trips-name">{trip.name}</span>
        <span className="trip-trips-meta">{rangeOf(trip, today)}</span>
        <SetupStatus setup={trip.setup} onRetry={onRetry ? () => onRetry(trip.id) : null} onTrash={onTrash ? () => onTrash(trip) : null} />
      </li>
    );
  }
  return (
    <li>
      <Link className="trip-trips-row" to={{ search: `?trip=${encodeURIComponent(trip.id)}` }}
        aria-label={`${trip.name}, ${rangeOf(trip, today)}${extra ? `, ${extra}` : ''}`}>
        <span className="trip-trips-name">{trip.name}</span>
        <span className="trip-trips-meta">{rangeOf(trip, today)}{extra ? ` · ${extra}` : ''}</span>
      </Link>
    </li>
  );
}

/** Trips other than the one on screen: what is coming, and the history, folded. */
function TripLists({ list, shownId, today, onRetry, onTrash }) {
  const [all, setAll] = useState(false);
  const others = list.trips.filter((t) => t.id !== shownId);
  const coming = others.filter((t) => t.state !== 'past').sort((a, b) => (a.start || '9999').localeCompare(b.start || '9999'));
  const past = others.filter((t) => t.state === 'past').sort((a, b) => (b.end || '').localeCompare(a.end || ''));
  if (!coming.length && !past.length) return null;
  const visible = all ? past : past.slice(0, SHOWN);
  return (
    <div className="trip-trips">
      {coming.length > 0 && (
        <section className="trip-card trip-panel" aria-labelledby="trip-coming-title">
          <h2 id="trip-coming-title" className="trip-subhead">Coming up</h2>
          <ul className="trip-trips-list">{coming.map((t) => <TripRow key={t.id} trip={t} today={today} onRetry={onRetry} onTrash={onTrash} />)}</ul>
        </section>
      )}
      {past.length > 0 && (
        <Fold id="past" title="Past trips" count={past.length} defaultOpen={false}>
          <ul className="trip-trips-list">{visible.map((t) => <TripRow key={t.id} trip={t} today={today} onRetry={onRetry} onTrash={onTrash} />)}</ul>
          {past.length > SHOWN && (
            <button type="button" className="btn" aria-expanded={all} onClick={() => setAll((v) => !v)}>
              {all ? 'Show fewer' : `Show all ${past.length}`}
            </button>
          )}
        </Fold>
      )}
    </div>
  );
}

/** No trip is current: say so, and where the next one comes from. */
function NoTrip({ hasOthers, onNew }) {
  return (
    <div className="trip-shell">
      <section className="trip-card trip-setup">
        <h1 className="trip-setup-title" tabIndex={-1}>No trip planned</h1>
        <p>
          {hasOthers ? 'Your past trips are kept below. ' : ''}
          {onNew ? 'Make one here, or add a trip to Travel Plans in Notion and it shows up here.' : 'A trip added to Travel Plans in Notion shows up here.'}
        </p>
        {onNew && <div className="trip-actions"><button type="button" className="btn btn-primary" onClick={onNew}>New trip</button></div>}
      </section>
    </div>
  );
}

/** A trip with dates and no plan: where it is, and the way to Notion to start one. */
function Idea({ trip, today, onSetUp, onRetry, onTrash, busy, error }) {
  const making = trip.setup && trip.setup.state !== 'done';
  return (
    <div className="trip-shell">
      <section className="trip-card trip-setup">
        <h1 tabIndex={-1}>{trip.name}</h1>
        <p className="trip-sub">{rangeOf(trip, today)}</p>
        {making ? (
          <SetupStatus setup={trip.setup} onRetry={onRetry ? () => onRetry(trip.id) : null} onTrash={onTrash ? () => onTrash(trip) : null} busy={busy} error={error} />
        ) : (
          <p>
            {trip.gone ? 'This trip is no longer in Notion. ' : 'There is no itinerary for this trip yet. '}
            Its plan appears here once its Itinerary and Places are in Notion.
          </p>
        )}
        {!making && (
          <div className="trip-actions">
            {onSetUp && !trip.gone && <button type="button" className="btn btn-primary" onClick={() => onSetUp(trip.id)} disabled={busy}>Set up planning</button>}
            {trip.url && !trip.gone && <a className="btn" href={trip.url} target="_blank" rel="noreferrer">Open in Notion</a>}
          </div>
        )}
        {error && !making && <p className="trip-error" role="alert">{error}</p>}
      </section>
    </div>
  );
}

/** What a change of dates did to the trip's Trip days rows, in a sentence for the notice (what went to the trash, what stayed and why). */
export function daysSaid(answer) {
  const days = answer && answer.days;
  if (!days) return '';
  const parts = [];
  if (days.removed) parts.push(`${days.removed} empty day ${days.removed === 1 ? 'row' : 'rows'} went to Notion's trash`);
  const kept = (days.kept || []).map((k) => `${k.title || k.day} (${k.reason})`);
  if (kept.length) parts.push(`kept ${kept.join(', ')}`);
  return parts.length ? `. ${parts.join('; ')}.`.replace(/\.\.$/, '.') : '';
}

/** What a Trash took, as the server lists it (`what`), for the notice. */
export function trashedWhat(answer) {
  const what = answer && Array.isArray(answer.what) ? answer.what : [];
  return what.length ? `: ${what.join(', ')}` : '';
}

export default function TripShell() {
  const [params, setParams] = useSearchParams();
  const [list, setList] = useState(null);
  const [kept, setKept] = useState(null);                        // the trips as last saved, used when none can be read
  const [failed, setFailed] = useState(false);
  const [noList, setNoList] = useState(false);                  // a server with no trips list at all (404)
  const [notice, setNotice] = useState(null);
  const today = zonedNow().iso;

  // Looks overlap (the poll while a trip is made, the reload after an action, the sheet's own): only the latest
  // one's answer is used, so an older answer arriving late never puts the list back (review L8).
  const looks = useRef(0);
  const [drawnLook, setDrawnLook] = useState(0);                // the look whose answer is on screen (focusHeading)
  const load = useCallback(async () => {
    looks.current += 1;
    const mine = looks.current;
    try {
      const got = await api.get('/trips', { params: { today } });
      if (mine !== looks.current) return;
      setList(got);
      setFailed(false);
      setNoList(false);
      setDrawnLook(mine);
      rememberTrips(got);
    } catch (err) {
      if (mine !== looks.current) return;
      setDrawnLook(mine);
      // A 404 is not a list that could not be read: there is none (an older server, or the demo copy). A current server
      // always has one, so what H2 is about, a lost signal or a 5xx, is never this.
      if (err?.status === 404) { rememberNoTrips(); setNoList(true); return; }
      // No signal and nothing from before but "this server has no list": the screen that server always had.
      const saved = recallTrips();
      if (!saved && recallNoTrips()) { setNoList(true); return; }
      setFailed(true);
      setKept(saved);
    }
  }, [today]);
  useEffect(() => { load(); }, [load]);

  const wanted = params.get('trip');
  // No answer from the server: the trips as this device last saw them, for what is already on screen to be seen
  // again (and for that trip's own offline copy to open), but never to change anything.
  const stale = !list && failed && Boolean(kept);
  const seen = list || (stale ? kept : NO_TRIPS);
  const known = seen.trips.find((t) => t.id === wanted);
  const current = seen.trips.find((t) => t.id === seen.current) || null;
  const shown = known || current;
  const planned = shown?.has_plan ? shown : null;

  // Every request from here to the next change is for the trip on screen. The trip is said in a
  // layout effect (before the browser paints) and the screen below is drawn only once it has been,
  // so nothing it reads while drawing, its offline copy included, is of another trip. It is let go
  // of when this screen goes, or when there is no trip to show.
  const plannedId = planned?.id || null;
  const plannedDefault = Boolean(planned?.default);
  const [applied, setApplied] = useState(null);
  useLayoutEffect(() => {
    setActiveTrip(plannedId, plannedDefault);
    setApplied(plannedId);
    return () => setActiveTrip(null);
  }, [plannedId, plannedDefault]);

  const goTo = (id) => setParams(id ? { trip: id } : {});

  // Anyone can make a trip; changing one is for whoever made it (the owner: any trip; the partner: her own, which
  // the list marks `can_edit`). The server enforces both, so the screen only offers what will work.
  const owner = !isPartner();
  // ...and not from a list this device saved: what is shown may be days old.
  const mayMake = !stale;
  const mayChange = !stale && (owner || Boolean(shown?.can_edit));
  const ownerOnly = owner && !stale;                        // pinning a trip as current, and the lists' retry and trash
  const [newKey, setNewKey] = useState(0);                      // a fresh sheet each time it opens
  const [newOpen, setNewOpen] = useState(false);
  const [newEver, setNewEver] = useState(false);                // a sheet stays drawn once opened, so it closes (and hands focus back) rather than vanishing
  const [editOpen, setEditOpen] = useState(false);
  const [editEver, setEditEver] = useState(false);
  const [editKey, setEditKey] = useState(0);                    // as New trip's: a save's "Saving…" and its values are not carried into the next
  const [rev, setRev] = useState(0);                            // the trip on screen is drawn again after a change to it
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState('');
  // Not under an open Edit trip: it sends what differs from the trip as listed, so a newer list would have it put back
  // what someone else changed meanwhile.
  useBackOnline(() => { if (!editOpen) load(); });
  const openNew = () => { setNewKey((k) => k + 1); setNewOpen(true); setNewEver(true); };
  const openEdit = () => { setEditKey((k) => k + 1); setEditOpen(true); setEditEver(true); };
  // A sheet's trigger can be gone when it closes (the trip it changed is gone, or new): focus goes to the page's heading,
  // in the commit that draws the answer to the look the change made (below). A setTimeout(0) guessed at when that
  // would be and came first, before load() had answered: focus went to the outgoing screen or to the page, every time
  // on a busy machine (the late-effects run, second review Nov 20), and on a phone whenever the network takes longer.
  const headingAfter = useRef(0);
  const focusHeading = () => { headingAfter.current = looks.current; };
  useLayoutEffect(() => {
    const wanted = headingAfter.current;
    if (!wanted || drawnLook < wanted) return;
    headingAfter.current = 0;
    document.querySelector('.trip-shell h1, .trip-shell h2')?.focus();
  }, [drawnLook]);

  // While any trip is being made, look again every few seconds so "Setting up" turns into the trip.
  const making = Boolean(list?.trips.some((t) => t.setup?.state === 'running'));
  useEffect(() => {
    if (!making) return undefined;
    const timer = setInterval(load, 3000);
    return () => clearInterval(timer);
  }, [making, load]);

  // The new trip is ready: open it, and say what the current-trip rule decided about it.
  const created = useCallback((item, fresh) => {
    setNewOpen(false);
    looks.current += 1;                                          // an answer still on its way is older than this one
    setList(fresh);
    setDrawnLook(looks.current);
    rememberTrips(fresh);
    setParams({ trip: item.id });
    setNotice({
      message: fresh.current === item.id
        ? `${item.name} is ready, and is now the current trip`
        : `${item.name} is ready. It becomes the current trip when it starts, or make it current from its page.`,
      undo: null,
    });
    focusHeading();
  }, [setParams]);
  const trashed = (name, answer) => {
    setNewOpen(false);
    setEditOpen(false);
    goTo(null);
    load();
    setNotice({ message: `${name} was moved to Notion's trash${trashedWhat(answer)}`, undo: null });
    focusHeading();
  };
  // A change to the trip on screen: it is drawn again (its money, zone and pin are the new ones), the notice names it
  // by its new name, and Undo writes back what was there (`back`, EditTrip.jsx).
  const afterEdit = async (item, changes, back, answer) => {
    setEditOpen(false);
    await load();
    setRev((r) => r + 1);
    setNotice({
      message: `${changes.name || item.name} was changed${daysSaid(answer)}`,
      undo: Object.keys(back).length ? async () => {
        await api.patch(`/trips/${encodeURIComponent(item.id)}`, back);
        await load();
        setRev((r) => r + 1);
      } : null,
    });
  };
  const clearNotice = useCallback(() => setNotice(null), []);

  // A trip whose setup stopped, or one to set up from an idea: each is a request, and what is wrong comes back in words.
  // Answers whether it worked.
  const post = async (id, what, path) => {
    setBusy(true);
    setProblem('');
    try {
      const answer = await api.post(`/trips/${encodeURIComponent(id)}/${path}`);
      await load();
      return answer || true;
    } catch (err) {
      setProblem(err.message || `${what} did not work.`);
      return false;
    } finally {
      setBusy(false);
    }
  };
  const retry = (id) => post(id, 'Trying again', 'setup');
  const setUp = (id) => post(id, 'Setting up the plan', 'setup');
  // Said only when it was done (the server may refuse: it is still being made).
  const trashTrip = async (t) => {
    const done = await post(t.id, 'Moving it to the trash', 'trash');
    if (done) setNotice({ message: `${t.name} was moved to Notion's trash${trashedWhat(done)}`, undo: null });
  };

  // Make a trip current, or let go of the choice; either can be undone. A refusal or a lost connection is said, not swallowed.
  const pin = async (id) => {
    const before = seen.pinned ? seen.current : null;
    const name = id ? seen.trips.find((t) => t.id === id)?.name : null;
    setBusy(true);
    setProblem('');
    try {
      if (id) await api.post(`/trips/${encodeURIComponent(id)}/pin`, undefined, { params: { today } });
      else await api.del('/trips/pin', { params: { today } });
      goTo(null);
      await load();
      setNotice({
        message: id ? `${name} is now the current trip` : 'Choosing the current trip by date again',
        undo: async () => {
          if (before) await api.post(`/trips/${encodeURIComponent(before)}/pin`, undefined, { params: { today } });
          else await api.del('/trips/pin', { params: { today } });
          await load();
        },
      });
    } catch (err) {
      setProblem(err.message || 'That did not work.');
    } finally {
      setBusy(false);
    }
  };

  // A server with no trips list: the screen as it always was (one trip, Mexico City's).
  if (!list && noList) return <TripApp />;
  // No answer and nothing saved: say so, and offer another try. Never Mexico City's plan in its place (review H2).
  if (!list && failed && !kept) {
    return (
      <div className="trip-shell">
        <section className="trip-card trip-setup">
          <h1 className="trip-setup-title" tabIndex={-1}>The trips could not be read</h1>
          <p role="alert">The trips could not be read just now: no signal, or the server did not answer. Nothing was changed.</p>
          <div className="trip-actions"><button type="button" className="btn btn-primary" onClick={load}>Try again</button></div>
        </section>
      </div>
    );
  }
  if (!list && !stale) return <div className="trip-shell"><p className="trip-dim">Loading the trip&hellip;</p></div>;

  const away = shown && current?.id !== shown.id;
  const pinnedHere = seen.pinned && shown && seen.current === shown.id;
  const canPin = ownerOnly && shown?.has_plan && !shown.gone;

  return (
    <>
      <div className="trip-shell trip-bar">
        {stale && (
          <p className="trip-bar-note">
            The trips as last saved on this device.{' '}
            <button type="button" className="trip-link" onClick={load}>Try again</button>
          </p>
        )}
        <p className="trip-bar-note">
          {away && (
            <>
              {shown.state === 'past' ? 'A past trip. ' : 'Another trip. '}
              {current && <Link className="trip-link" to={{ search: '' }}>Back to {current.name}</Link>}
              {current && canPin ? ' · ' : ''}
              {canPin && <button type="button" className="trip-link" disabled={busy} onClick={() => pin(shown.id)}>Make this the current trip</button>}
            </>
          )}
          {pinnedHere && (
            <>
              Kept as the current trip.
              {ownerOnly && <>{' '}<button type="button" className="trip-link" disabled={busy} onClick={() => pin(null)}>Choose by date again</button></>}
            </>
          )}
        </p>
        {/* With no trip on screen the empty view has its own New trip; with one, it is here beside Edit trip. */}
        {mayMake && shown && (
          <div className="trip-bar-actions">
            {mayChange && !shown.default && !shown.gone && !(shown.setup && shown.setup.state !== 'done') && (
              <button type="button" className="btn" onClick={openEdit}>Edit trip</button>
            )}
            <button type="button" className="btn" onClick={openNew}>New trip</button>
          </div>
        )}
      </div>

      {!shown && <NoTrip hasOthers={seen.trips.length > 0} onNew={mayMake ? openNew : null} />}
      {shown && !planned && (
        <Idea trip={shown} today={today} busy={busy} error={problem} onSetUp={mayChange ? setUp : null}
          onRetry={mayChange ? retry : null} onTrash={mayChange ? trashTrip : null} />
      )}
      {planned && applied === planned.id && <TripApp key={`${planned.id}:${rev}`} />}

      <div className="trip-shell">
        <TripLists list={seen} shownId={shown?.id} today={today}
          onRetry={ownerOnly ? retry : null} onTrash={ownerOnly ? trashTrip : null} />
        {problem && !(shown && !planned) && <p className="trip-error" role="alert">{problem}</p>}
      </div>
      <Suspense fallback={null}>
        {mayMake && newEver && (
          <NewTrip key={newKey} open={newOpen} today={today} onClose={() => { setNewOpen(false); load(); }}
            onDone={created} onTrashed={trashed} />
        )}
        {mayChange && editEver && shown && !shown.default && (
          <EditTrip key={`${shown.id}:${editKey}`} open={editOpen} trip={shown} onClose={() => setEditOpen(false)} onSaved={afterEdit} onTrashed={trashed} />
        )}
      </Suspense>
      <Notice notice={notice} onDone={clearNotice} />
    </>
  );
}
