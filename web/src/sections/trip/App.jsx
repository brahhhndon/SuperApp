import { Fragment, lazy, Suspense, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { useLocation } from 'react-router';
import { dayDate, timeColumn } from '../../shared/time.js';
import { trip as api } from '../../shared/api.js';
import Icon from '../../shared/Icon.jsx';
import SectionTabs from '../../shared/SectionTabs.jsx';
import SharedFold from '../../shared/Fold.jsx';
import ArrangeButton from '../../shared/ArrangeButton.jsx';
import { useArrangement } from '../../shared/arrange.js';
import {
  ago, bookingOf, countdown, dayLabel, directionsUrl, eventOf, findingOf, hostOf, isPast, isStale,
  nowAndNext, openNowLabel, openOf, plainLabel, recallPlan,
  forgetTrip, rememberPlan, tripKey, runOutcome, runProgress, stopTarget, tripActive, tripRange, untilLabel, walkLabel,
  worstOpen, zonedNow, changesLabel, nothingChanged, stopBookingLinks, bookedStops, clockLabel, timeLabel, twelveHour,
  linkProps, initialTab, initialDay, dayAfter, bookingProgress, TABS, tripTabs, deadlineLabel, TRAVEL, uberUrl, leaveBy,
  eveningBooking, rememberPlaces, recallPlaces, openNowLabel as openLabel, mapsOpenIn, setMapsOpenIn,
  HOURS_CHECK, needsBackup, durationLabel, readBring, writeBring, hoursFor, isBooked,
} from './lib.js';

import { EditContext } from './editing.js';
import { changedFields, drafts, keepDraft, onSaved, rebaseDraft, recallDraft, savedDraft } from './drafts.js';
import { useNow } from '../../shared/store/clock.js';
import { setLiveTrip } from '../../shared/store/live.js';
import { useBackOnline } from '../../shared/store/status.js';
import { StopLiveCheck } from './LiveCheck.jsx';
import { usePullToRefresh } from './pull.js';
import { FxContext, dollars } from './money.js';
import { TripConfigContext, fromPlan } from './tripConfig.js';
import AddToDay from './AddToDay.jsx';
import { BookLinks, Chip, Fold, Linked, PlaceFacts, PlaceLink, Prose, WriteUp } from './parts.jsx';
import { PlaceContext } from './places.js';
import PushCard from './PushCard.jsx';
import MenuCard from './MenuCard.jsx';
import { AlsoNear, BookingProgress, Crawls, DayHeading, DayStrip, Muertos, WorthBooking } from './Guide.jsx';
import PlaceActions from './PlaceActions.jsx';
import { OfflineCard, ShowDriver } from './Offline.jsx';
import PlaceSheet from './PlaceSheet.jsx';
import Bookings from './Bookings.jsx';
import { leaveFrom, legLabel, useLegs } from './transit.js';
import { getActiveTrip } from '../../shared/api.js';
import { isPartner, viewerStorage } from '../../shared/viewer.js';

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

const SHORT_LIST = 6;
const POLL_MS = 3000;
const CLOCK_MS = 60000;

/**
 * What one online check found, shown as a proposal: the verdict, the hours as
 * the source states them, the source's own words, and where they came from.
 * Nothing here changes the plan — Notion does.
 */
function Finding({ finding, compact = false }) {
  if (!finding) return null;
  const state = findingOf(finding.status);
  const quiet = ['unsupported', 'not-found', 'no-results', 'error'].includes(finding.status);
  return (
    <div className={`trip-finding${quiet ? ' is-quiet' : ''}`}>
      <p className="trip-finding-head">
        <Chip tone={state.tone}>{state.label}</Chip>
        {finding.found && !quiet && <span className="trip-finding-found">{finding.found}</span>}
      </p>
      {!compact && finding.detail?.why && <p className="trip-dim">{finding.detail.why}</p>}
      {finding.quote && !quiet && <blockquote className="trip-quote">{finding.quote}</blockquote>}
      <p className="trip-meta">
        {finding.source_url && !quiet ? (
          <a className="trip-link" href={finding.source_url} {...linkProps(finding.source_url)}>
            {finding.source_title || hostOf(finding.source_url)} →
          </a>
        ) : null}
        {finding.source_url && !quiet ? ' · ' : ''}
        checked {ago(finding.created_at)}
        {finding.as_of ? ` · source dated ${finding.as_of}` : ''}
      </p>
    </div>
  );
}

/** A research button with its one line of state underneath. */
function ResearchControl({ label, run, noun, available, onStart, starting }) {
  const progress = runProgress(run, noun);
  const reason = available && !available.ok ? available.reasons.join('; ') : '';
  return (
    <div className="trip-research">
      {/* No onStart: nothing to start here, only what was found. */}
      {onStart && (
        <button
          type="button"
          className="btn"
          onClick={onStart}
          disabled={Boolean(progress) || starting || Boolean(reason)}
        >
          <Icon name="search" /> {progress ? 'Checking…' : label}
        </button>
      )}
      <p className="trip-meta" role="status">
        {reason ? `Can’t run here: ${reason}.` : progress || runOutcome(run)}
      </p>
    </div>
  );
}

function Events({ events, run, available, onStart, starting }) {
  return (
    <Fold id="events" headingId="trip-events-title" title="Found online"
      count={events.length}>
      <p className="trip-dim">
        Events in your dates found by searching, from sources that date them 2026, set against the plan.
      </p>
      <ResearchControl
        label="Find events"
        run={run}
        noun="searches"
        available={available}
        onStart={onStart}
        starting={starting}
      />
      {events.length > 0 && (
        <ul className="trip-tasks is-status">
          {events.map((event) => {
            const info = event.detail?.event || {};
            const state = eventOf(event.status);
            return (
              <li key={event.id} className="trip-task">
                <Chip tone={state.tone}>{state.label}</Chip>
                <div className="trip-task-main">
                  <p className="trip-task-name">{event.name}</p>
                  <p className="trip-meta">
                    {dayLabel(info.date)}{info.time ? ` · ${twelveHour(info.time)}` : ''}
                    {info.place ? ` · ${info.place}` : ''}
                  </p>
                  {/* Only a mismatch needs a sentence; the chip already says the rest. */}
                  {['time-differs', 'date-differs'].includes(event.status) && event.detail?.why && (
                    <p className="trip-task-detail"><Linked text={event.detail.why} /></p>
                  )}
                  {event.quote && <blockquote className="trip-quote">{event.quote}</blockquote>}
                </div>
                {event.source_url && (
                  <a className="trip-link" href={event.source_url} {...linkProps(event.source_url)}>
                    {hostOf(event.source_url) || 'Source'} →
                  </a>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </Fold>
  );
}

/**
 * The buttons a stop needs on a phone: get there, book or manage it, and see
 * it in Notion. Booking links come from the stop's own Link and notes and its
 * places' "How to book" — OpenTable, Tock, Resy, Ticketmaster, WhatsApp — and
 * a platform link opens that platform's app when the phone has it.
 */
function Actions({ stop }) {
  // A booked stop is bought: "Find on Ticketmaster" would lead to buying it
  // again. Real links (Manage booking, the order's page) stay.
  const { mapCity } = useContext(TripConfigContext);
  const booked = stop.booking?.status === 'booked';
  const links = stopBookingLinks(stop, mapCity).filter((l) => !(booked && l.kind === 'search'));
  return (
    <div className="trip-actions">
      <GoButtons target={stopTarget(stop)} />
      <BookLinks links={links} />
      {stop.url && (
        <a className="btn" href={stop.url} {...linkProps(stop.url)}>
          Notion →
        </a>
      )}
    </div>
  );
}

/**
 * Getting there: a walk by default, with transit, a drive and an Uber beside
 * it. Coyoacán and Teotihuacán are not walks, and a phone in the street
 * should not have to retype the destination into another app.
 */
function GoButtons({ target }) {
  const { mapCity } = useContext(TripConfigContext);
  const walk = directionsUrl(target, 'walking', { city: mapCity });
  if (!walk) return null;
  const uber = uberUrl(target);
  return (
    <span className="trip-go" role="group" aria-label="Get there">
      <a className="btn btn-primary" href={walk} {...linkProps(walk)}><Icon name="place" /> Walk</a>
      {TRAVEL.filter((t) => t.id !== 'walking').map((t) => {
        const href = directionsUrl(target, t.id, { city: mapCity });
        return <a key={t.id} className="btn trip-go-alt" href={href} {...linkProps(href)}>{t.label}</a>;
      })}
      {uber && <a className="btn trip-go-alt" href={uber} {...linkProps(uber)}>Uber</a>}
    </span>
  );
}

/**
 * Where we're staying, above the tabs on every one of them (owner,
 * 2026-10-25: the address was nowhere in the app). Folded, it is one line
 * with the address; open, the way home and a copy of the address for a
 * driver or a form. From the house-icon callout on the trip's Notion page (stay.py).
 */
export function HomeCard({ stay }) {
  const { isDefault, spanish, emergency, plug } = useContext(TripConfigContext);   // the Spanish driver card is for a Spanish-speaking trip (review2 L1; the owner, 2026-11-12)
  const driverCard = isDefault || Boolean(spanish);
  const [copied, setCopied] = useState('');
  const [driver, setDriver] = useState(false);
  if (!stay?.address) return null;
  const copy = async () => {
    try {
      await globalThis.navigator.clipboard.writeText(stay.address);
      setCopied('Copied.');
    } catch {
      setCopied('Copying is not allowed here: press and hold the address to copy it.');
    }
  };
  return (
    <Fold id="home" title="Home" defaultOpen={false} className="trip-home"
      aside={<span className="trip-meta trip-home-short">{stay.address.split(',').slice(0, 2).join(',')}</span>}>
      <p className="trip-home-address">{stay.address}</p>
      {stay.note && <p className="trip-dim">{stay.note}</p>}
      {(emergency || plug) && (
        <p className="trip-meta">
          {emergency && <>Emergency: <strong>{emergency}</strong></>}
          {emergency && plug ? ' · ' : ''}
          {plug && <>Plug {[].concat(plug.types || []).join(', ')}{plug.volts ? `, ${plug.volts} V` : ''}{plug.hertz ? ` / ${plug.hertz} Hz` : ''}</>}
        </p>
      )}
      <div className="trip-actions">
        <GoButtons target={{ ...stay, name: undefined }} />
        <button type="button" className="btn" onClick={copy}>Copy address</button>
        {/* The taxi home at night is what Show driver is for: a card in Spanish, so Mexico City's trip only. */}
        {driverCard && <button type="button" className="btn" onClick={() => setDriver(true)}>Show driver</button>}
      </div>
      {copied && <p className="trip-meta" role="status">{copied}</p>}
      <ShowDriver place={driver ? { name: stay.name || 'Casa', address: stay.address } : null} onClose={() => setDriver(false)} />
    </Fold>
  );
}

/**
 * The stop's tickets, fetched when wanted: Notion signs file links for an
 * hour, so the plan carries only the count and this asks for fresh ones.
 */
function Tickets({ stop }) {
  const [state, setState] = useState('closed');
  const [files, setFiles] = useState([]);
  const [error, setError] = useState('');
  if (!stop.tickets) {
    // Booked through a ticket platform, nothing attached in Notion: say where
    // the tickets are and how to make them one tap here. The phone showed a
    // "Find on Ticketmaster" button leading to the box office instead.
    const platform = stop.reservation?.platform;
    if (stop.booking?.status === 'booked' && platform && /ticketmaster|tock|tour/i.test(platform)) {
      return (
        <p className="trip-dim">
          Tickets are in the {platform} app. Add a screenshot or the PDF to this stop’s <strong>Tickets</strong> in Notion
          and an “Open tickets” button appears here.
        </p>
      );
    }
    return null;
  }
  const fetchThem = async () => {
    setState('loading');
    setError('');
    try {
      const got = await api.get(`/stops/${stop.id}/tickets`);
      setFiles(got.tickets || []);
      setState('open');
    } catch (err) {
      setState('closed');
      setError(err.message || 'Could not fetch the tickets.');
    }
  };
  return (
    <div className="trip-tickets">
      {state === 'open' ? (
        <div className="trip-actions">
          {files.map((f) => (
            <a key={f.url} className="btn btn-primary" href={f.url} target="_blank" rel="noopener noreferrer">
              <Icon name="calendar" /> {f.name}
            </a>
          ))}
          {files.length === 0 && <p className="trip-dim">No files on the page after all.</p>}
        </div>
      ) : (
        <div className="trip-actions">
          <button type="button" className="btn btn-primary" onClick={fetchThem} disabled={state === 'loading'}>
            <Icon name="calendar" /> {state === 'loading' ? 'Fetching…' : `Open ${stop.tickets === 1 ? 'the ticket' : `${stop.tickets} tickets`}`}
          </button>
        </div>
      )}
      {error && <p className="trip-meta" role="alert">{error}</p>}
    </div>
  );
}

/**
 * When to leave for what is next, from where the phone is. One tap asks for
 * the position; nothing tracks it between taps.
 */
function LeaveBy({ next, minute }) {
  const [here, setHere] = useState(null);
  const [state, setState] = useState('idle');
  const [message, setMessage] = useState('');
  // Google's transit time from here, when the server has one (transit.py); the walk below otherwise.
  const [route, setRoute] = useState(null);
  const nextId = next?.id;
  useEffect(() => {
    let live = true;
    if (here && nextId) leaveFrom(here, nextId).then((r) => { if (live) setRoute(r ? { ...r, for: nextId } : null); });
    return () => { live = false; };
  }, [here, nextId]);
  if (!next || next.starts == null) return null;
  const locate = () => {
    if (!globalThis.navigator?.geolocation) { setMessage('This browser cannot share a location.'); return; }
    setState('locating');
    globalThis.navigator.geolocation.getCurrentPosition(
      (pos) => { setState('idle'); setHere({ lat: pos.coords.latitude, lon: pos.coords.longitude }); },
      (err) => {
        setState('idle');
        setMessage(err.code === 1 ? 'Location is blocked for this site.' : 'Could not find where you are.');
      },
      { enableHighAccuracy: true, timeout: 12000, maximumAge: 60000 },
    );
  };
  const walked = leaveBy(next, here, minute);
  const byTransit = route?.for === nextId && route?.best?.mode === 'transit' && route.leave != null;
  const plan = byTransit ? { ...walked, leave: route.leave, slack: route.leave - minute } : walked;
  return (
    <div className="trip-leave">
      {plan ? (
        <p className={`trip-leave-line${plan.slack < 0 ? ' is-late' : plan.slack <= 10 ? ' is-soon' : ''}`}>
          <strong>{plan.slack < 0 ? 'Leave now' : plan.slack === 0 ? 'Leave now' : `Leave by ${timeLabel(plan.leave)}`}</strong>
          {byTransit
            ? <>{' · '}{route.best.minutes} min by transit (a {route.walk.minutes} min walk)</>
            : <>{' · '}{plan.walk} min walk ({plan.meters >= 1000 ? `${(plan.meters / 1000).toFixed(1)} km` : `${plan.meters} m`})</>}
          {plan.slack > 0 && ` · ${untilLabel(plan.slack).replace(/^in /, '')} to spare`}
          {!byTransit && plan.walk > 35 && ' · too far to walk: see Transit or Uber'}
        </p>
      ) : (
        <button type="button" className="btn" onClick={locate} disabled={state !== 'idle'}>
          <Icon name="place" /> {state === 'locating' ? 'Finding you…' : 'When should I leave?'}
        </button>
      )}
      {message && <p className="trip-meta" role="status">{message}</p>}
    </div>
  );
}

const TERMS_INLINE = 120;   // characters of policy and deposit shown without a tap

/** One fact of a stop: its label in a column of its own, the value beside it. */
function Fact({ label, className, children }) {
  return <div className={className}><dt>{label}</dt><dd>{children}</dd></div>;
}

/** Whether Notion's Confirmation only repeats the booking line (the same number). */
export function repeatsBooking(confirmation, reservation) {
  const number = reservation?.number;
  return Boolean(confirmation && number && String(confirmation).includes(String(number)));
}

/**
 * A booking as the venue will ask for it: the number, where it lives, how many
 * and under whose name, then what it costs to change — from Notion's
 * reservation columns. Empty columns are simply left out.
 *
 * The owner on the phone (2026-10-29): the open stop said the same booking
 * twice and its cancel terms four times, under labels too small to find. So
 * one labeled list: the booking, the deadlines, the cost and who to call. A
 * Confirmation that repeats the booking's number is not said again; the full
 * policy, and the deposit when the cost already says what is charged, fold
 * under one tap, there but out of the way. `level` is that fold's heading: 3
 * under a day, 4 where the stop's own name is the h3 (Tonight).
 */
function Reservation({ stop, full = true, level = 3 }) {
  const r = stop.reservation || {};
  const head = [r.number && `#${r.number}`, r.platform, r.party && `${r.party} ${r.party === 1 ? 'person' : 'people'}`,
    r.name && `under ${r.name}`].filter(Boolean).join(' · ');
  const until = (d) => `${dayLabel(d.date)}${d.minute != null ? `, ${timeLabel(d.minute)}` : ''}`;
  const confirmation = repeatsBooking(stop.confirmation, r) ? '' : stop.confirmation;
  const deposit = r.deposit && r.deposit !== 'None' ? r.deposit : '';
  const terms = full ? [r.policy && ['Policy', r.policy], deposit && stop.cost && ['Deposit', deposit]].filter(Boolean) : [];
  // A short policy ("No refunds.") is a line like the rest; a long one folds.
  const folded = terms.reduce((n, [, text]) => n + text.length, 0) > TERMS_INLINE ? terms : [];
  if (!head && !confirmation && !stop.cost && !r.policy && !deposit && !r.cancel_by && !r.reconfirm_by && !r.contact) return null;
  return (
    <div className="trip-res">
      <dl className="trip-kv">
        {head && <Fact label="Booking" className="is-booking">{head}</Fact>}
        {confirmation && <Fact label="Confirmation"><Linked text={confirmation} /></Fact>}
        {r.reconfirm_by && <Fact label="Reconfirm by">{until(r.reconfirm_by)}</Fact>}
        {r.cancel_by && <Fact label="Free to cancel until">{until(r.cancel_by)}</Fact>}
        {stop.cost && <Fact label="Cost"><Linked text={stop.cost} /></Fact>}
        {full && deposit && !stop.cost && <Fact label="Deposit"><Linked text={deposit} /></Fact>}
        {!folded.length && terms.map(([label, text]) => <Fact key={label} label={label}><Linked text={text} /></Fact>)}
        {r.contact && <Fact label="Contact"><Linked text={r.contact} /></Fact>}
      </dl>
      {folded.length > 0 && (
        <SharedFold id={`trip:terms:${stop.id}`} level={level} defaultOpen={false}
          title={folded.map(([label], i) => (i ? label.toLowerCase() : label)).join(' and ')} className="trip-terms" titleClassName="trip-terms-title">
          <dl className="trip-kv">
            {folded.map(([label, text]) => <Fact key={label} label={label}><Linked text={text} /></Fact>)}
          </dl>
        </SharedFold>
      )}
    </div>
  );
}

/**
 * What is happening now, and what is next — the first thing on a phone during
 * the trip. Everything needed at the door is here without opening anything:
 * the time, the confirmation, the contacts, and the way there.
 */
function NowCard({ days, todayIso, minute }) {
  const { now, next, minutesToNext } = nowAndNext(days, todayIso, minute);
  if (!now && !next) {
    return (
      <section className="trip-card trip-now" aria-label="Now">
        <p className="trip-now-label">Nothing else timed today</p>
        <p className="trip-dim">The rest of the day is in the list below, and the map is yours.</p>
      </section>
    );
  }
  const featured = now || next;
  const place = featured.places?.[0];
  const where = [featured.time, plainLabel(place?.neighborhood || place?.zone), featured.address].filter(Boolean).join(' · ');
  // Folds like every card (2026-10-28); folded, it still says what
  // and where, and what comes next.
  const then = now && next ? `Then ${next.name} ${untilLabel(minutesToNext)}` : '';
  return (
    <Fold id="now" label="Now" className="trip-card trip-now" titleClassName="trip-now-name"
      eyebrow={now ? 'Now' : `Next · ${untilLabel(minutesToNext)}`}
      title={featured.name} summary={[where, then].filter(Boolean).join(' · ')}>
      <p className="trip-meta">{where}</p>
      {place && <PlaceFacts place={place} date={featured.date} />}
      <Reservation stop={featured} full={false} />
      {featured.notes && <Prose className="trip-now-notes" text={featured.notes} pageId={featured.id} />}
      {!now && <LeaveBy next={next} minute={minute} />}
      {/* Keyed by the stop: this card moves on by itself, and what was fetched for the last stop (its tickets, its
          write-up) must go with it, not stay under the next one's name at the door. */}
      <Tickets key={`tickets-${featured.id}`} stop={featured} />
      <Actions stop={featured} />
      <WriteUp key={`plan-${featured.id}`} pageId={featured.id} label="The plan for this stop" />
      {now && next && (
        <p className="trip-now-then">
          Then <strong>{next.name}</strong> {untilLabel(minutesToNext)}
          {next.time ? ` (${twelveHour(next.time)})` : ''}
        </p>
      )}
    </Fold>
  );
}

function Reminders({ items, id = 'reminders', title = 'Don’t forget' }) {
  const { act } = useContext(EditContext);
  const [busy, setBusy] = useState('');
  if (!items?.length) return null;
  const reconfirm = async (r) => {
    setBusy(r.stop_id);
    try {
      await act(() => api.post(`/stops/${r.stop_id}/reservation`, { status: 'Reconfirmed' }), `${r.stop}: reconfirmed`,
        () => api.post(`/stops/${r.stop_id}/reservation`, { status: 'Booked' }));
    } finally {
      setBusy('');
    }
  };
  return (
    <Fold id={id} headingId={`trip-${id}-title`} title={title} className="trip-reminders"
      count={items.length}>
      <ul className="trip-tasks">
        {items.map((r) => (
          <li key={`${r.stop_id}-${r.date}-${r.kind || 'note'}`} className="trip-task">
            <Chip tone={r.days_left <= 1 ? 'critical' : r.days_left <= 3 ? 'warning' : 'dim'}>
              {r.days_left === 0 ? 'Today' : r.days_left === 1 ? 'Tomorrow' : dayLabel(r.date)}
              {r.minute != null ? ` ${timeLabel(r.minute)}` : ''}
            </Chip>
            <div className="trip-task-main">
              <p className="trip-task-name"><span className="trip-key">{deadlineLabel(r).replace(/ \d.*$/, '')}</span> {r.stop}</p>
              <p className="trip-task-detail"><Linked text={r.text} /></p>
              {r.kind === 'reconfirm' && (
                <div className="trip-actions">
                  <button type="button" className="btn" disabled={busy === r.stop_id}
                    onClick={() => reconfirm(r)}>
                    {busy === r.stop_id ? 'Saving…' : 'Mark reconfirmed'}
                  </button>
                </div>
              )}
            </div>
          </li>
        ))}
      </ul>
    </Fold>
  );
}

const KINDS = [
  { id: 'all', label: 'All' },
  { id: 'eat', label: 'Eat' },
  { id: 'coffee', label: 'Coffee' },
  { id: 'drink', label: 'Drink' },
  { id: 'see', label: 'See' },
];
const NEARBY_KEY = 'trip.nearby.v1';

/**
 * Around me: the trip's own researched places near where the phone is, open
 * now where that is known. The position goes to this app's server and nowhere
 * else, and only when asked — nothing tracks you between taps.
 */
function AroundMe({ timeZone }) {
  const { mapCity } = useContext(TripConfigContext);
  const [kind, setKind] = useState('all');
  const [openOnly, setOpenOnly] = useState(false);
  const [result, setResult] = useState(() => {
    try { return JSON.parse(viewerStorage()?.getItem(tripKey(NEARBY_KEY)) || 'null'); } catch { return null; }
  });
  const [state, setState] = useState('idle');
  const [message, setMessage] = useState('');
  const [position, setPosition] = useState(null);

  const ask = useCallback(async (coords, nextKind, nextOpen) => {
    setState('loading');
    setMessage('');
    const at = new Date();
    // The places' hours are Mexico City's, so "open now" is asked on its clock.
    const clock = zonedNow(timeZone, at);
    try {
      const body = await api.post('/nearby', {
        lat: coords.latitude, lon: coords.longitude, date: clock.iso, minute: clock.minute,
        kind: nextKind, open_only: nextOpen,
      });
      const saved = { at: at.toISOString(), kind: nextKind, openOnly: nextOpen, ...body };
      setResult(saved);
      try { viewerStorage()?.setItem(tripKey(NEARBY_KEY), JSON.stringify(saved)); } catch { /* convenience only */ }
      setState('idle');
    } catch (err) {
      setState('idle');
      setMessage(err.message || 'Could not reach the app. The list below is the last one found.');
    }
  }, [timeZone]);

  const locate = useCallback((nextKind = kind, nextOpen = openOnly) => {
    if (!globalThis.navigator?.geolocation) {
      setMessage('This browser cannot share a location.');
      return;
    }
    setState('locating');
    globalThis.navigator.geolocation.getCurrentPosition(
      (pos) => { setPosition(pos.coords); ask(pos.coords, nextKind, nextOpen); },
      (err) => {
        setState('idle');
        setMessage(err.code === 1
          ? 'Location is blocked for this site. Allow it in the browser’s settings to search nearby.'
          : 'Could not find where you are. Try again in the open.');
      },
      { enableHighAccuracy: true, timeout: 12000, maximumAge: 60000 },
    );
  }, [ask, kind, openOnly]);

  const refilter = (nextKind, nextOpen) => {
    setKind(nextKind);
    setOpenOnly(nextOpen);
    if (position) ask(position, nextKind, nextOpen);
  };

  const busy = state !== 'idle';
  return (
    <Fold id="around" headingId="trip-around-title" title="Around me" className="trip-around"
      aside={result ? <span className="trip-meta">{ago(result.at)}</span> : null}>
      <p className="trip-dim">From the trip’s own list — the places friends named and guides ranked.</p>
      <div className="trip-filters" data-scroll-hint role="group" aria-label="What kind of place">
        {KINDS.map((k) => (
          <button key={k.id} type="button" className={`trip-filter${kind === k.id ? ' is-on' : ''}`}
            aria-pressed={kind === k.id} onClick={() => refilter(k.id, openOnly)}>
            {k.label}
          </button>
        ))}
        <button type="button" className={`trip-filter${openOnly ? ' is-on' : ''}`} aria-pressed={openOnly}
          onClick={() => refilter(kind, !openOnly)}>
          Open now
        </button>
      </div>
      <button type="button" className="btn btn-primary trip-around-go" onClick={() => locate()} disabled={busy}>
        <Icon name="place" /> {state === 'locating' ? 'Finding you…' : state === 'loading' ? 'Looking…' : 'What’s near me'}
      </button>
      {message && <p className="trip-meta" role="status">{message}</p>}
      {result?.places?.length === 0 && <p className="trip-dim">Nothing from the list within walking distance.</p>}
      {result?.places?.length > 0 && (
        <ul className="trip-tasks">
          {result.places.map((p) => {
            const open = openNowLabel(p.open);
            const friend = p.friends?.[0];
            const directions = directionsUrl(p, 'walking', { city: mapCity });
            return (
              <li key={p.id} className="trip-task trip-near">
                <Chip tone={open.tone}>{open.label}</Chip>
                <div className="trip-task-main">
                  <p className="trip-task-name">
                    {p.name}
                    {/* The place's own rating, in its own word: "Worth it" is not "Standout". */}
                    {(plainLabel(p.priority) || plainLabel(p.pick) === 'Standout') && (
                      <span className="trip-badge"> {plainLabel(p.priority) || 'Standout'}</span>
                    )}
                  </p>
                  {p.endorsement?.lists?.length > 0 && <p className="trip-recs">{p.endorsement.lists.join(' · ')}</p>}
                  <p className="trip-meta">
                    {[walkLabel(p), plainLabel(p.type), p.neighborhood].filter(Boolean).join(' · ')}
                  </p>
                  {friend && <blockquote className="trip-quote">{friend.said} <cite>— {friend.who}</cite></blockquote>}
                  {!friend && p.accolades && <p className="trip-dim">{p.accolades}</p>}
                  <PlaceActions place={p} />
                </div>
                {directions && (
                  <a className="trip-link" href={directions} {...linkProps(directions)}>Go →</a>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {result?.approximate && (
        <p className="trip-footnote">Walking times marked ≈ use rounded map positions; directions open the place itself.</p>
      )}
    </Fold>
  );
}

/**
 * Phone and watch alerts: the trip written into Google Calendar, kept in step
 * with Notion after every refresh. Off until asked for, and turning it off
 * takes back every event it put in — and only those.
 */
function CalendarCard({ calendar, onChange }) {
  const [busy, setBusy] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [message, setMessage] = useState('');
  if (!calendar) return null;
  const { enabled, events, last, available } = calendar;

  const flip = async (on) => {
    setBusy(true);
    setMessage('');
    try {
      await onChange(on);
      setConfirming(false);
    } catch (err) {
      setMessage(err.message || 'The calendar could not be updated.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <Fold id="calendar" headingId="trip-calendar-title" title="Phone & watch alerts" className="trip-calendar"
      aside={enabled ? <Chip tone={last?.ok === false ? 'warning' : 'positive'}>{last?.ok === false ? 'Needs a look' : 'On'}</Chip> : null}>
      {enabled ? (
        <>
          <p>
            {events} event{events === 1 ? '' : 's'} in Google Calendar, kept in step with Notion on every refresh.
            {last?.at && ` Last update ${ago(last.at)}: ${last.message}.`}
          </p>
          {confirming ? (
            <div className="trip-actions">
              <button type="button" className="btn btn-primary" onClick={() => flip(false)} disabled={busy}>
                {busy ? 'Removing…' : `Remove all ${events} from my calendar`}
              </button>
              <button type="button" className="btn" onClick={() => setConfirming(false)} disabled={busy}>
                Keep them
              </button>
            </div>
          ) : (
            <div className="trip-actions">
              <button type="button" className="btn" onClick={() => setConfirming(true)}>
                Turn off
              </button>
            </div>
          )}
        </>
      ) : (
        <>
          <p>
            Every booked or timed stop, and every deadline in the notes, as a Google Calendar event with
            the address, confirmation and an alert — an hour before a table, three before a flight. They
            reach your phone, your watch and Notion Calendar like any other event.
          </p>
          <div className="trip-actions">
            <button type="button" className="btn btn-primary" onClick={() => flip(true)}
              disabled={busy || !available?.ok}>
              <Icon name="calendar" /> {busy ? 'Adding…' : 'Add the trip to my calendar'}
            </button>
          </div>
          {!available?.ok && available?.reason && <p className="trip-meta">{available.reason}</p>}
        </>
      )}
      {message && <p className="trip-banner" role="alert">{message}</p>}
    </Fold>
  );
}

/** Everything confirmed, in order, with what you need to show or change it. */
function Booked({ days, toBook }) {
  const { mapCity } = useContext(TripConfigContext);
  const booked = bookedStops(days);
  const waiting = (toBook || []).filter((s) => s.booking.status === 'pending');
  return (
    <Fold id="booked" title="Booked" count={booked.length}>
      {booked.length === 0 ? (
        <p className="trip-dim">Nothing booked yet.</p>
      ) : (
        <ul className="trip-tasks">
          {booked.map((stop) => (
            <li key={stop.id} className="trip-task trip-booked-row">
              <Chip tone="positive">
                {/* Your own words for the time when you wrote some — "Lands 11:45am
                    (departs JFK 8:10am New York time)" says more about a flight
                    than its departure on Mexico City's clock. */}
                {dayLabel(stop.date)}{timeColumn(stop.time, stop.starts) ? ` · ${timeColumn(stop.time, stop.starts)}` : ''}
              </Chip>
              <div className="trip-task-main">
                <p className="trip-task-name">{stop.name}</p>
                <Reservation stop={stop} />
                <Actions stop={stop} />
              </div>
            </li>
          ))}
        </ul>
      )}
      {waiting.length > 0 && (
        <>
          <p className="trip-subhead">Waiting on a reply</p>
          <ul className="trip-tasks">
            {waiting.map((stop) => (
              <li key={stop.id} className="trip-task">
                <Chip tone="dim">{dayLabel(stop.date)}</Chip>
                <div className="trip-task-main">
                  <p className="trip-task-name">{stop.name}</p>
                  <p className="trip-meta">{stop.booking.detail}</p>
                  {stop.confirmation && <p className="trip-task-detail"><Linked text={stop.confirmation} /></p>}
                  <div className="trip-actions trip-booklinks"><BookLinks links={stopBookingLinks(stop, mapCity)} limit={2} /></div>
                </div>
              </li>
            ))}
          </ul>
        </>
      )}
    </Fold>
  );
}

/** Where directions open on this phone: the Google Maps app, Apple Maps, or the web. */
const MAPS_NAMES = { app: 'Google Maps app', apple: 'Apple Maps', web: 'in the browser' };

function DirectionsCard() {
  const [choice, setChoice] = useState(() => mapsOpenIn());
  const pick = (value) => { setMapsOpenIn(value); setChoice(value); };
  return (
    <Fold id="directions" title="Directions" defaultOpen={false}
      aside={<span className="trip-meta">{MAPS_NAMES[choice]}</span>}>
      <p className="trip-dim">
        Where the Walk, Transit and Drive buttons open. The Google Maps app opens directly; if this phone has
        no Google Maps, choose Apple Maps or the browser.
      </p>
      <div className="trip-seg" role="group" aria-label="Directions open in">
        {[['app', 'Google Maps'], ['apple', 'Apple Maps'], ['web', 'Browser']].map(([value, label]) => (
          <button key={value} type="button" className={`trip-seg-btn${choice === value ? ' is-on' : ''}`}
            aria-pressed={choice === value} onClick={() => pick(value)}>{label}</button>
        ))}
      </div>
    </Fold>
  );
}

/** What the trip's money is worth, for the menu in front of you (pesos for Mexico City, euros for Paris). */
function PesosCard({ fx }) {
  const { word, symbol, code, quote } = useContext(TripConfigContext);
  const [amount, setAmount] = useState('1000');
  const units = Number(String(amount).replace(/[^\d.]/g, ''));
  return (
    <Fold id="pesos" title={word} defaultOpen={false}
      aside={fx?.rate ? <span className="trip-meta">{symbol}100 ≈ {dollars(100, fx.rate, quote)}</span> : null}>
      {fx?.same ? <p className="trip-dim">This trip’s money is read as {quote === 'US$' ? 'dollars' : quote}: there is nothing to convert.</p>
      : fx?.rate ? (
        <>
          <div className="trip-pesos">
            <label className="trip-field">
              <span className="trip-key">{symbol}</span>
              <input autoComplete="off" type="text" inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} aria-label={word} />
            </label>
            <p className="trip-pesos-out" aria-live="polite">{units > 0 ? `≈ ${dollars(units, fx.rate, quote)}` : '—'}</p>
          </div>
          <p className="trip-meta">
            1 {code} = {fx.rate.toFixed(4)} {fx.quote || 'USD'}{fx.date ? ` on ${dayDate(fx.date)}` : ''}, {fx.source && fx.source !== 'Frankfurter' ? fx.source.toLowerCase() : <>from{' '}
            <a className="trip-inline" href="https://frankfurter.dev/" target="_blank" rel="noopener noreferrer">Frankfurter</a></>}.
            Every {symbol} amount in a note shows its {quote === 'US$' ? 'dollars' : quote} too.
          </p>
        </>
      ) : <p className="trip-dim">No rate yet — it is read once a day when the plan loads.</p>}
    </Fold>
  );
}

const GUIDE_NAMES = { days: 'Trip days', muertos: 'Día de Muertos events', crawls: 'Crawls', crawl_stops: 'Crawl stops' };

/** Which of the guide's Notion databases the last sync read, and why not. */
function GuideStatus({ guide }) {
  if (!guide) return null;
  const failed = Object.entries(guide).filter(([, g]) => g.error);
  return (
    <Fold id="guide-status" title="The guide in Notion" titleClassName="trip-subtitle">
      <ul className="trip-guide-status">
        {Object.entries(GUIDE_NAMES).map(([key, name]) => {
          const g = guide[key] || {};
          return (
            <li key={key}>
              <Chip tone={g.error ? 'warning' : 'positive'}>{g.error ? 'Not read' : `${g.rows} rows`}</Chip>
              <span>{name}{g.error && <span className="trip-meta"> — {g.error}</span>}</span>
            </li>
          );
        })}
      </ul>
      {failed.length > 0 && (
        <p className="trip-dim">
          A database the integration cannot see needs sharing: open it in Notion, ••• → Connections, and add the
          integration. The rest of the trip is unaffected.
        </p>
      )}
    </Fold>
  );
}

function Setup({ missing }) {
  return (
    <section className="trip-card trip-setup">
      <h2>Connect your trip in Notion</h2>
      <p className="trip-dim">
        This section reads the trip&rsquo;s Itinerary and Places databases from Notion. It does
        not change them.
      </p>
      <ol className="trip-steps">
        <li>
          Create an internal integration at notion.so/profile/integrations, with
          <strong> Read content</strong> only, and copy its secret.
        </li>
        <li>
          On the trip&rsquo;s page in Notion: <strong>••• → Connections</strong>, and add the
          integration.
        </li>
        <li>
          Put the secret and the two databases&rsquo; ids in <code>.env</code>, then
          <code> docker compose up -d</code>.
        </li>
      </ol>
      {missing?.length > 0 && (
        <p className="trip-dim">
          Not set yet: {missing.map((name) => <code key={name}>{name} </code>)}
        </p>
      )}
    </section>
  );
}

function SyncBanner({ sync }) {
  const attempt = sync?.last_attempt;
  const success = sync?.last_success;
  const failed = attempt && !attempt.ok && (!success || attempt.id > success.id);
  const missing = success?.missing_properties || [];
  if (!failed && !missing.length) return null;
  return (
    <div className="trip-banner" role="status">
      {failed && (
        <p>
          <strong>The last sync failed.</strong> {attempt.error}
          {success && ` Showing the trip as it was ${ago(success.finished_at)}.`}
        </p>
      )}
      {missing.length > 0 && (
        <p>
          Notion has no column named {missing.join(', ')} — anything read from{' '}
          {missing.length === 1 ? 'it' : 'them'} shows as blank.
        </p>
      )}
    </div>
  );
}

function BookNext({ items }) {
  const { mapCity } = useContext(TripConfigContext);
  const [all, setAll] = useState(false);
  const shown = all ? items : items.slice(0, SHORT_LIST);
  return (
    <Fold id="book" headingId="trip-book-title" title="Book next"
      count={items.length}>
      {items.length === 0 ? (
        <p className="trip-dim">Nothing left to book.</p>
      ) : (
        <ul className="trip-tasks is-status">
          {shown.map((stop) => {
            const state = bookingOf(stop.booking.status);
            const place = stop.places.find((p) => p.name === stop.booking.place) || stop.places[0];
            return (
              <li key={stop.id} className="trip-task">
                <Chip tone={state.tone}>{state.label}</Chip>
                <div className="trip-task-main">
                  <p className="trip-task-name">{stop.name}</p>
                  <p className="trip-meta">
                    {dayLabel(stop.date)}{stop.time ? ` · ${timeColumn(stop.time, stop.starts)}` : ''}
                    {place && place.name !== stop.name ? ` · ${place.name}` : ''}
                  </p>
                  <p className="trip-task-detail"><Linked text={stop.booking.detail} /></p>
                  {place?.how_to_book && <p className="trip-how">{twelveHour(place.how_to_book)}</p>}
                  <div className="trip-actions trip-booklinks"><BookLinks links={stopBookingLinks(stop, mapCity)} limit={2} /></div>
                </div>
                {stop.url && (
                  <a className="trip-link" href={stop.url} {...linkProps(stop.url)}>
                    Notion →
                  </a>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {items.length > SHORT_LIST && (
        <button type="button" className="trip-more" onClick={() => setAll((v) => !v)}>
          {all ? 'Show fewer' : `Show all ${items.length}`}
        </button>
      )}
    </Fold>
  );
}

function HoursCheck({ issues, unchecked, run, available, onStart, starting }) {
  return (
    <Fold id="hours" headingId="trip-hours-title" title="Hours to check"
      count={issues.length}>
      <ResearchControl
        label="Check online"
        run={run}
        noun="places"
        available={available}
        onStart={onStart}
        starting={starting}
      />
      {issues.length === 0 ? (
        <p className="trip-dim">
          Every stop with readable hours is open when the plan has you there.
        </p>
      ) : (
        <ul className="trip-tasks is-status">
          {issues.map((issue) => {
            const state = openOf(issue.status);
            return (
              <li key={`${issue.stop_id}-${issue.place}`} className="trip-task">
                <Chip tone={state.tone}>{state.label}</Chip>
                <div className="trip-task-main">
                  <p className="trip-task-name">{issue.stop}</p>
                  <p className="trip-meta">
                    {dayLabel(issue.date)}{issue.time ? ` · ${twelveHour(issue.time)}` : ''}
                    {issue.place && issue.place !== issue.stop ? ` · ${issue.place}` : ''}
                  </p>
                  <p className="trip-task-detail"><Linked text={issue.detail} /></p>
                  {issue.finding && <Finding finding={issue.finding} compact />}
                </div>
              </li>
            );
          })}
        </ul>
      )}
      {unchecked > 0 && (
        <p className="trip-footnote">
          {unchecked} {unchecked === 1 ? 'stop has' : 'stops have'} hours that could not be read
          or none recorded.
        </p>
      )}
    </Fold>
  );
}

/**
 * Plan checks: Itinerary fields that contradict each other — a stop marked
 * "No booking needed" with a Sold out or Requested reservation, or two stops
 * that clash. Read-only; the fix is made in Notion. Closed-at-that-time is
 * "Hours to check" above.
 */
const CHECK_KIND = { overlap: 'Clash', booking: 'Booking', hours: 'Hours', calendar: 'Calendar' };

function PlanChecks({ checks }) {
  if (!checks) return null;
  return (
    <Fold id="plan-checks" title="Plan checks" count={checks.length}>
      {checks.length === 0 ? (
        <p className="trip-dim">
          No stop’s fields contradict each other, no two planned stops clash, the research’s hours check has no
          warnings, and nothing clashes with the calendar.
        </p>
      ) : (
        <ul className="trip-tasks is-status">
          {checks.map((c) => (
            <li key={`${c.kind}-${c.stop_id}-${c.other_id || ''}`} className="trip-task">
              <Chip tone={c.severity === 'closed' ? 'critical' : 'warning'}>{CHECK_KIND[c.kind] || 'Check'}</Chip>
              <div className="trip-task-main">
                <p className="trip-task-name">{c.stop}</p>
                <p className="trip-meta">{dayLabel(c.date)}{c.time ? ` · ${twelveHour(c.time)}` : ''}</p>
                <p className="trip-task-detail"><Linked text={c.detail} /></p>
              </div>
            </li>
          ))}
        </ul>
      )}
    </Fold>
  );
}

/** The line over a form that was filled back in with typing left before, and the way to drop it. */
function Recalled({ words, onDiscard, busy }) {
  if (!words) return null;
  return (
    <div className="trip-recalled">
      <p className="trip-meta" role="status">{words}</p>
      <button type="button" className="btn" onClick={onDiscard} disabled={busy}>Discard it</button>
    </div>
  );
}

/**
 * Changing a stop from the app: mark it booked, change its time or notes, or —
 * for one added here — take it back out. Each change goes to Notion at once.
 */
function StopEdits({ stop }) {
  const { act, reload } = useContext(EditContext);
  const [mode, setMode] = useState(null);
  // What is typed is kept as it is typed (drafts.js), until Save, Cancel or Discard: closing the stop or changing
  // the day used to drop it. `recalled` is the line that says it was filled back in.
  const editKey = `${stop.id}:edit`;
  const bookedKey = `${stop.id}:booked`;
  const [recalled, setRecalled] = useState('');
  const firstField = useRef(null);
  const [confirmation, setConfirmation] = useState('');
  // The confirmation this person has seen: a save leaves it out when it was not changed, and otherwise sends both,
  // so one written in Notion since is not written over unseen. Typing filled back in is over the one it began from.
  const [opened, setOpened] = useState('');
  const openBooked = () => {
    const now = { confirmation: stop.confirmation || '' };
    const kept = recallDraft(bookedKey, now);
    setOpened((kept?.initial || now).confirmation);
    setConfirmation((kept?.values || now).confirmation);
    setRecalled(kept?.words || '');
    setMode('booked');
  };
  const typeConfirmation = (value) => {
    setConfirmation(value);
    keepDraft(bookedKey, { confirmation: opened }, { confirmation: value });
  };
  // One typed before the stop was booked elsewhere can still be reached. Not on a reconfirmed stop, which saving
  // would take back to Booked.
  const [leftTyped, setLeftTyped] = useState(() => drafts.has(bookedKey));
  // What the form opened with: a save sends only the fields changed from it, so an untouched Date keeps its
  // end and untouched Notes keep their formatting and anyone else's newer words (review 2026-11-15, #2).
  const [base, setBase] = useState({ clock: '', time: '', notes: '' });
  const [values, setValues] = useState(base);
  const { clock, time, notes } = values;
  const openEdit = () => {
    const now = { clock: stop.exact && stop.starts != null ? clockLabel(stop.starts) : '',
      time: stop.time || '', notes: stop.notes || '' };
    const kept = recallDraft(editKey, now);
    setBase(now);
    setValues(kept?.values || now);
    setRecalled(kept?.words || '');
    setMode('edit');
  };
  const typeEdit = (field) => (e) => {
    const next = { ...values, [field]: e.target.value };
    setValues(next);
    keepDraft(editKey, base, next);
  };
  const cancel = () => {
    drafts.delete(mode === 'booked' ? bookedKey : editKey);
    setLeftTyped(drafts.has(bookedKey));
    setMode(null);
  };
  const discard = () => {
    if (mode === 'booked') {
      drafts.delete(bookedKey);
      openBooked();
    } else {
      drafts.delete(editKey);
      openEdit();
    }
    firstField.current?.focus();
  };
  // A save may finish after its form was closed and opened again: this hears of it either way. Typed over since,
  // the newer typing and its form stay, over what was saved.
  useEffect(() => onSaved((key, changes, done) => {
    if (key !== editKey && key !== bookedKey) return;
    const form = key === editKey ? 'edit' : 'booked';
    if (done) {
      setMode((m) => (m === form ? null : m));
      if (form === 'booked') setLeftTyped(false);
    } else if (form === 'edit') setBase((b) => ({ ...b, ...changes }));
    else setOpened((was) => changes.confirmation ?? was);
  }), [editKey, bookedKey]);
  const here = useRef(false);
  useEffect(() => {
    here.current = true;
    return () => { here.current = false; };
  }, []);
  const changed = changedFields(base, values);
  const back = Object.fromEntries(Object.keys(changed).map((k) => [k, base[k]]));
  // Taking the time out drops the stop's end too, and an edit cannot write an end back. A stop with no end counts as
  // an hour, so only one of another length would come back changed: that one gets no Undo.
  const lostEnd = changed.clock === '' && stop.ends - stop.starts !== 60;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  // `save`: the form this is for, by its key, and the fields it sends.
  const run = async (fn, save) => {
    const entry = save && drafts.get(save.key);
    setBusy(true);
    setError('');
    try {
      await fn();
      // Trimmed, as Notion answers them: a space at the end is not a change someone made since.
      if (save) savedDraft(save.key, entry, Object.fromEntries(Object.entries(save.changes).map(([k, v]) => [k, v.trim()])));
    } catch (err) {
      setError(err.message || 'That did not save.');
      // Refused for a confirmation Notion has now: the message names it, so the next press has seen it.
      const now = err.body?.detail?.confirmation;
      if (typeof now === 'string' && here.current) {
        setOpened(now);
        rebaseDraft(bookedKey, { confirmation: now });
        await reload?.();
      }
    } finally {
      setBusy(false);
    }
  };

  const booked = isBooked(stop);
  const sentBooked = confirmation === opened ? {} : { confirmation, opened };
  const needsReconfirm = Boolean(stop.reservation?.reconfirm_by) && stop.reservation?.status !== 'Reconfirmed';
  return (
    <div className="trip-edit">
      {mode === 'booked' && (
        <div className="trip-edit-form" role="group" aria-label="Mark booked">
          <Recalled words={recalled} onDiscard={discard} busy={busy} />
          <label className="trip-field">
            <span className="trip-key">Confirmation</span>
            <input ref={firstField} autoComplete="off" type="text" value={confirmation} placeholder="Number, name on the booking…"
              onChange={(e) => typeConfirmation(e.target.value)} />
          </label>
          <div className="trip-actions">
            <button type="button" className="btn btn-primary" disabled={busy}
              onClick={() => run(() => act(() => api.post(`/stops/${stop.id}/booked`, sentBooked),
                `${stop.name}: booked`,
                isPartner() ? undefined : ({ undo }) => api.post(`/stops/${stop.id}/booked/undo`, { undo })),
              { key: bookedKey, changes: { confirmation } })}>
              {busy ? 'Saving…' : 'Save as booked'}
            </button>
            <button type="button" className="btn" onClick={cancel} disabled={busy}>Cancel</button>
          </div>
        </div>
      )}
      {mode === 'edit' && (
        <div className="trip-edit-form" role="group" aria-label="Edit time and notes">
          <Recalled words={recalled} onDiscard={discard} busy={busy} />
          <label className="trip-field">
            <span className="trip-key">Time</span>
            <input ref={firstField} type="time" value={clock} onChange={typeEdit('clock')} />
          </label>
          <label className="trip-field">
            <span className="trip-key">Time, in words</span>
            <input autoComplete="off" type="text" value={time} placeholder="Dinner, after the show…" onChange={typeEdit('time')} />
          </label>
          <label className="trip-field">
            <span className="trip-key">Notes</span>
            <textarea rows={4} value={notes} onChange={typeEdit('notes')} />
          </label>
          <div className="trip-actions">
            <button type="button" className="btn btn-primary" disabled={busy}
              onClick={() => (Object.keys(changed).length
                ? run(() => act(() => api.patch(`/stops/${stop.id}`, changed), `${stop.name}: saved`,
                  lostEnd ? undefined : () => api.patch(`/stops/${stop.id}`, back)), { key: editKey, changes: changed })
                : cancel())}>
              {busy ? 'Saving…' : 'Save'}
            </button>
            <button type="button" className="btn" onClick={cancel} disabled={busy}>Cancel</button>
          </div>
        </div>
      )}
      {!mode && (
        <div className="trip-actions">
          {(!booked || (leftTyped && stop.reservation?.status !== 'Reconfirmed')) && <button type="button" className="btn" onClick={openBooked}>Mark booked</button>}
          {needsReconfirm && (
            <button type="button" className="btn" disabled={busy}
              onClick={() => run(() => act(() => api.post(`/stops/${stop.id}/reservation`, { status: 'Reconfirmed' }),
                `${stop.name}: reconfirmed`, () => api.post(`/stops/${stop.id}/reservation`, { status: 'Booked' })))}>
              Mark reconfirmed
            </button>
          )}
          <button type="button" className="btn" onClick={openEdit}>Edit time &amp; notes</button>
          {stop.added_here && (
            <button type="button" className="btn" disabled={busy}
              onClick={() => run(() => act(() => api.del(`/stops/${stop.id}`), `${stop.name}: removed`,
                // The routes that put these back are the owner's: no Undo that the server would refuse her.
                isPartner() ? undefined : () => api.post(`/stops/${stop.id}/restore`)))}>
              Remove
            </button>
          )}
        </div>
      )}
      {error && <p className="trip-meta" role="alert">{error}</p>}
    </div>
  );
}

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

/** The stop's Bring list as boxes to tick; the ticks stay on this phone. */
function BringList({ stop }) {
  const [ticks, setTicks] = useState(() => readBring()[stop.id] || []);
  if (!stop.bring?.length) return null;
  const toggle = (item) => {
    const next = ticks.includes(item) ? ticks.filter((t) => t !== item) : [...ticks, item];
    setTicks(next);
    writeBring({ ...readBring(), [stop.id]: next });
  };
  return (
    <fieldset className="trip-bring">
      <legend className="trip-key">Bring</legend>
      {stop.bring.map((item) => (
        <label key={item} className="trip-bring-item">
          <input type="checkbox" checked={ticks.includes(item)} onChange={() => toggle(item)} />
          <span>{item}</span>
        </label>
      ))}
    </fieldset>
  );
}

/** Why a stop's Backup is showing, in a few words. */
function backupReason(stop) {
  const state = stop.hours_check?.state;
  if (state === 'closed') return 'the hours check says it is closed then';
  if (state === 'warning') return 'the hours check has a warning';
  return 'outdoors, and rain is likely';
}

function StopRow({ stop, todayIso, minute, isNow, weather = null }) {
  const { isDefault } = useContext(TripConfigContext);        // Día de Muertos hours are Mexico City's (review M5)
  const { open: openPlace } = useContext(PlaceContext);
  const [open, setOpen] = useState(Boolean(isNow));
  const booking = bookingOf(stop.booking.status);
  const worst = worstOpen(stop.open);
  // The research's own check, written in Notion, where there is one; it knew
  // the holiday hours and the booking. The app's reading of Hours otherwise.
  const researched = stop.hours_check ? HOURS_CHECK[stop.hours_check.state] : null;
  const hours = stop.hours_check ? null : (worst ? openOf(worst.status) : null);
  const backup = needsBackup(stop, weather);
  const solo = (stop.who || []).length === 1;
  const zone = stop.places.map((p) => plainLabel(p.zone)).find(Boolean);
  const detailId = `trip-stop-${stop.id}`;

  return (
    <li className={`trip-stop${stop.optional ? ' is-optional' : ''}${isPast(stop, todayIso, minute) ? ' is-past' : ''}${isNow ? ' is-now' : ''}${open ? ' is-open' : ''}`}>
      <button
        type="button"
        className="trip-stop-row"
        aria-expanded={open}
        aria-controls={detailId}
        onClick={() => setOpen((v) => !v)}
      >
        <span className="trip-time">{stop.time ? timeColumn(stop.time, stop.starts) : '—'}</span>
        <span className="trip-stop-main">
          <span className="trip-stop-name">{stop.name}</span>
          <span className="trip-meta">
            {[plainLabel(stop.kind), zone, durationLabel(stop.duration), solo ? `${stop.who[0]} only` : '',
              stop.optional ? 'optional' : ''].filter(Boolean).join(' · ')}
          </span>
          {/* The note, cut to two lines, so a day reads without opening every
              stop; the whole of it, and the rest, is one tap away. */}
          {!open && stop.notes && <span className="trip-stop-preview">{twelveHour(stop.notes)}</span>}
        </span>
        <span className="trip-stop-marks">
          {researched && researched.tone !== 'positive' && researched.tone !== 'quiet' && (
            <Chip tone={researched.tone}>{researched.label}</Chip>
          )}
          {hours && worst.status !== 'open' && worst.status !== 'unknown' && (
            <Chip tone={hours.tone}>{hours.label}</Chip>
          )}
          <Chip tone={booking.tone}>{booking.label}</Chip>
        </span>
        {/* Which way it goes, as every folding card in the app says it. */}
        <span className="fold-mark trip-stop-chev" aria-hidden="true" />
      </button>
      {open && (
        <div className="trip-stop-detail" id={detailId}>
          {researched && (
            <p className="trip-hourscheck"><Chip tone={researched.tone}>{researched.label}</Chip> {twelveHour(stop.hours_check.text)}</p>
          )}
          {backup && (
            <p className="trip-backup" role="note"><span className="trip-key">Backup</span> <Linked text={stop.backup} />
              <span className="trip-dim"> — {backupReason(stop)}</span></p>
          )}
          <Reservation stop={stop} />
          {stop.booking.status !== 'booked' && stop.booking.status !== 'none-needed' && (
            <dl className="trip-kv"><Fact label="Booking">{stop.booking.detail}</Fact></dl>
          )}
          {/* Where. Who goes and for how long are on the row above ("the partner
              only", "1 h 45 min"), so not again here. */}
          {(stop.address || stop.getting_there) && (
            <dl className="trip-kv">
              {stop.address && <Fact label="Address">{stop.address}</Fact>}
              {stop.getting_there && <Fact label="Getting there">{twelveHour(stop.getting_there)}</Fact>}
            </dl>
          )}
          <BringList stop={stop} />
          {stop.places.map((place) => {
            const check = stop.open.find((c) => c.place === place.name);
            return (
              <div key={place.id} className="trip-place">
                <p className="trip-place-name">
                  <PlaceLink place={place} onOpen={openPlace} />
                  {place.priority && <span className="trip-dim"> · {plainLabel(place.priority)}</span>}
                </p>
                {/* The hours check above already says whether it is open then. */}
                {check && !researched && <p className="trip-dim">{twelveHour(check.detail)}</p>}
                {place.hours && !hoursFor(place, stop.date, isDefault).holiday && <p><span className="trip-key">Hours</span> {twelveHour(place.hours)}</p>}
                {hoursFor(place, stop.date, isDefault).holiday && place.hours && (
                  <p className="trip-dim"><span className="trip-key">Regular hours</span> {twelveHour(place.hours)}</p>
                )}
                <PlaceFacts place={place} date={stop.date} />
                <Finding finding={place.finding} />
                {/* Once it is booked, how to book is the booking above. */}
                {place.how_to_book && stop.booking.status !== 'booked' && (
                  <p><span className="trip-key">How to book</span> <Linked text={place.how_to_book} /></p>
                )}
                {place.friends?.map((f) => (
                  <blockquote key={f.who} className="trip-quote">{f.said} <cite>— {f.who}</cite></blockquote>
                ))}
              </div>
            );
          })}
          {stop.notes && (
            <div className="trip-stop-notes">
              <p className="trip-label">Notes</p>
              <Prose text={stop.notes} pageId={stop.id} />
            </div>
          )}
          <Tickets stop={stop} />
          <Actions stop={stop} />
          <StopLiveCheck stop={stop} />
          <WriteUp pageId={stop.id} label="The plan for this stop" />
          <StopEdits stop={stop} />
        </div>
      )}
    </li>
  );
}

/**
 * The night, planned on a laptop: the evening's booking with everything the
 * door will ask for, and what is open near it afterwards — asked of the
 * trip's own places at the booking's end, on its day. The one thing a wide
 * screen can show beside the day that a phone cannot.
 */
function Tonight({ day }) {
  const { open } = useContext(PlaceContext);
  const stop = eveningBooking(day);
  const [after, setAfter] = useState(null);
  const [error, setError] = useState('');
  const place = stop?.places?.[0];
  useEffect(() => {
    setAfter(null);
    setError('');
    if (!stop || place?.lat == null || place?.lon == null) return undefined;
    let live = true;
    // Dinner that ends at 12:30am ends on the next day, whose hours are the ones that matter
    // (review, Dec 24 2026: it asked for 12:30am on the day itself, the night before).
    const ends = stop.ends ?? stop.starts + 120;
    api.post('/nearby', { lat: place.lat, lon: place.lon, date: ends >= 1440 ? dayAfter(stop.date) : stop.date, minute: ends % 1440, kind: 'drink', open_only: true, limit: 6 })
      .then((body) => { if (live) setAfter(body?.places || []); })
      .catch((err) => { if (live) setError(err.message || 'Could not look nearby.'); });
    return () => { live = false; };
  }, [stop?.id, place?.lat, place?.lon]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!day) return null;
  return (
    <aside className="trip-tonight" aria-label="Tonight">
      <Fold id="tonight" title={day.date ? `${dayLabel(day.date)} night` : 'Tonight'} titleClassName="trip-subtitle">
        {stop ? (
          <>
            <h3 className="trip-tonight-name">{stop.name}</h3>
            <p className="trip-meta">{[timeColumn(stop.time, stop.starts), plainLabel(place?.neighborhood || place?.zone), stop.address].filter(Boolean).join(' · ')}</p>
            <Reservation stop={stop} level={4} />
            <Actions stop={stop} />
          </>
        ) : <p className="trip-dim">Nothing booked for the evening. Crawls has routes to drop in; Explore has the rest.</p>}
      </Fold>
      {stop && place?.lat != null && (
        <Fold id="after" title="After, nearby and open" titleClassName="trip-subtitle">
          <p className="trip-meta">Bars within a walk of {place.name}, open at {timeLabel(Math.min((stop.ends ?? stop.starts + 120) % 1440, 1439))} that night.</p>
          {error && <p className="trip-meta" role="status">{error}</p>}
          {after && after.length === 0 && <p className="trip-dim">Nothing from the list with hours that late — Explore’s “Drink & dance” has the rest.</p>}
          {after && after.length > 0 && (
            <ul className="trip-results">
              {after.map((p) => (
                <li key={p.id} className="trip-result">
                  <button type="button" className="trip-result-btn" onClick={() => open(p)}>
                    <span className={`trip-swatch trip-pin-${p.endorsement?.group || 'research'}`} aria-hidden="true" />
                    <span className="trip-result-main">
                      <span className="trip-result-name">{p.name}</span>
                      <span className="trip-meta">{[plainLabel(p.priority), plainLabel(p.type), p.neighborhood].filter(Boolean).join(' · ')}</span>
                      {p.friends?.[0] && <span className="trip-meta">“{p.friends[0].said.slice(0, 90)}” — {p.friends[0].who}</span>}
                    </span>
                    <span className="trip-result-side">
                      <span className="trip-meta">{walkLabel(p)}</span>
                      <Chip tone={openLabel(p.open).tone}>{openLabel(p.open).label}</Chip>
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </Fold>
      )}
    </aside>
  );
}

/**
 * The plan, one day at a time: a strip of days, then the chosen day's
 * headline, its warnings, its stops in clock order, and what else is good
 * near them. During the trip it opens on today.
 */
function PlanDays({ days, day, todayIso, minute, onDay, muertosDays, weather }) {
  const { now } = nowAndNext(days, todayIso, minute);
  const chosen = days.find((d) => d.date === day) || days[0];
  // The time between stops: Google's transit time where configured, the walk otherwise (transit.js).
  const legs = useLegs(chosen?.date, chosen?.stops);
  if (!chosen) return <p className="trip-dim">No days in the plan yet.</p>;
  return (
    <section className="trip-days" aria-label="Day by day">
      <DayStrip days={days} selected={chosen.date} todayIso={todayIso} onSelect={onDay} muertosDays={muertosDays} />
      <div className={`trip-card trip-day${chosen.date === todayIso ? ' is-today' : ''}`}>
        <DayHeading day={chosen} todayIso={todayIso} forecast={weather?.days?.[chosen.date] || null} />
        <ol className="trip-stops" aria-label={`Stops on ${dayLabel(chosen.date) || chosen.label}`}>
          {chosen.stops.map((stop) => (
            <Fragment key={stop.id}>
              <StopRow stop={stop} todayIso={todayIso} minute={minute} isNow={now?.id === stop.id}
                weather={chosen.weather} />
              {legs[stop.id] && <li className="trip-leg">{legLabel(legs[stop.id])}</li>}
            </Fragment>
          ))}
        </ol>
        {chosen.date !== 'undated' && <AddToDay day={chosen.date} empty={chosen.stops.length === 0} />}
      </div>
      <AlsoNear day={chosen} />
    </section>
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
