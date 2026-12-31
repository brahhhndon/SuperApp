/** What a phone in the street opens first: where to be now, when to leave, tonight, home, and what is near. */
import { useCallback, useContext, useEffect, useState } from 'react';
import { timeColumn } from '../../shared/time.js';
import { trip as api } from '../../shared/api.js';
import Icon from '../../shared/Icon.jsx';
import {
  ago, dayAfter, dayLabel, directionsUrl, eveningBooking, leaveBy, linkProps, nowAndNext, openNowLabel,
  openNowLabel as openLabel, plainLabel, timeLabel, tripKey, twelveHour, untilLabel, walkLabel, zonedNow,
} from './lib.js';
import { TripConfigContext } from './tripConfig.js';
import { Chip, Fold, PlaceFacts, Prose, WriteUp } from './parts.jsx';
import { PlaceContext } from './places.js';
import PlaceActions from './PlaceActions.jsx';
import { ShowDriver } from './Offline.jsx';
import { leaveFrom } from './transit.js';
import { viewerStorage } from '../../shared/viewer.js';
import { Actions, GoButtons, Reservation, Tickets } from './Stop.jsx';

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

/**
 * What is happening now, and what is next — the first thing on a phone during
 * the trip. Everything needed at the door is here without opening anything:
 * the time, the confirmation, the contacts, and the way there.
 */
export function NowCard({ days, todayIso, minute }) {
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
export function AroundMe({ timeZone }) {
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
 * The night, planned on a laptop: the evening's booking with everything the
 * door will ask for, and what is open near it afterwards — asked of the
 * trip's own places at the booking's end, on its day. The one thing a wide
 * screen can show beside the day that a phone cannot.
 */
export function Tonight({ day }) {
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
