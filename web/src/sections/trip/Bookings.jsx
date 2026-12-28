import { useCallback, useContext, useEffect, useState } from 'react';
import { trip as api } from '../../shared/api.js';
import { useBackOnline } from '../../shared/store/status.js';
import { isPartner } from '../../shared/viewer.js';
import { Chip, Fold } from './parts.jsx';
import { EditContext } from './editing.js';
import { dayLabel } from './lib.js';

/**
 * Bookings from confirmation emails (spec trip.md, "Bookings"; apps/trip/bookings.py).
 *
 * A flight or a stay whose schema.org markup fell on this trip's dates is listed here, with its
 * confirmation and, for a flight in the next 48 hours, what FlightAware says of it: gate, delay,
 * cancellation. Nothing is in the itinerary until he presses "Add to the itinerary" and confirms the
 * preview: that writes the stop to Notion (the same edit every other one is). The Unfiled tray (what
 * the model read, or what matched no one trip) is his alone: the server refuses it to her, and it is
 * not drawn for her.
 */

/** "8:40pm" for an instant, on the clock of the airport it leaves from when known. */
export function instantLabel(iso, zone) {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  try {
    const text = new Intl.DateTimeFormat('en-US', { hour: 'numeric', minute: '2-digit', timeZone: zone || undefined }).format(d);
    return text.replace(/\s?([AP])M$/, (_, h) => `${h.toLowerCase()}m`);
  } catch {
    return '';
  }
}

/** The flight-status line: "Delayed 1h 40m · now 8:40pm · Gate B22", or why there is none. */
export function flightLine(status) {
  if (!status) return null;
  if (status.cancelled) return { tone: 'critical', text: 'Cancelled' };
  const parts = [];
  if (status.delay_min >= 15) {
    const h = Math.floor(status.delay_min / 60);
    const m = status.delay_min % 60;
    parts.push(`Delayed ${h ? `${h}h${m ? ` ${m}m` : ''}` : `${m}m`}`);
    parts.push(`now ${instantLabel(status.estimated, status.origin_tz)}`);
  } else if (status.estimated) {
    parts.push(status.departed ? 'Departed' : 'On time');
  }
  if (status.gate) parts.push(`Gate ${status.gate}${status.terminal ? ` · Terminal ${status.terminal}` : ''}`);
  if (!parts.length && status.error) return { tone: 'quiet', text: status.error };
  if (!parts.length) return null;
  return { tone: status.delay_min >= 15 ? 'warning' : 'positive', text: parts.join(' · ') };
}

function bookingWhen(b) {
  const f = b.fields || {};
  if (b.kind === 'flight') {
    const clock = (f.departs || '').slice(11, 16);
    return `${dayLabel(b.date)}${clock ? ` · departs ${clock}` : ''}`;
  }
  return b.until && b.until !== b.date ? `${dayLabel(b.date)} → ${dayLabel(b.until)}` : dayLabel(b.date);
}

function statusFor(b, flights) {
  return (flights || []).find((f) => f.booking_id === b.id || (b.stop_id && f.stop_id === b.stop_id)) || null;
}

function AddToItinerary({ booking, onDone }) {
  const { act } = useContext(EditContext);
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  if (booking.state === 'added') return <Chip tone="positive">In the itinerary</Chip>;
  if (booking.cancelled) return null;
  const confirm = async () => {
    setBusy(true);
    setError('');
    try {
      await act(() => api.post(`/bookings/${booking.id}/add`), `${booking.title} is in the itinerary`);
      setAsking(false);
      onDone();
    } catch (err) {
      setError(err.message || 'Notion did not take it.');
    } finally {
      setBusy(false);
    }
  };
  if (!asking) {
    return <button type="button" className="btn" onClick={() => setAsking(true)}>Add to the itinerary</button>;
  }
  const f = booking.fields || {};
  return (
    <div className="trip-confirm" role="group" aria-label="Add to the itinerary">
      <p className="trip-meta">
        Adds “{booking.title}” on {dayLabel(booking.date)} to the itinerary in Notion, marked Booked
        {f.confirmation ? ` with ${f.confirmation}` : ''}.
      </p>
      <div className="trip-actions">
        <button type="button" className="btn btn-primary" onClick={confirm} disabled={busy}>
          {busy ? 'Adding…' : 'Confirm'}
        </button>
        <button type="button" className="btn" onClick={() => setAsking(false)} disabled={busy}>Cancel</button>
      </div>
      {error && <p className="trip-banner" role="alert">{error}</p>}
    </div>
  );
}

/**
 * A change an email made to a booking whose stop is in the itinerary (bookings.py): said once it is on the stop, or
 * asked, with the preview and one tap, when a model read it, when he had set the stop's time himself, or when Notion
 * did not take it. Left alone, the stop stays as it is and the button stays here.
 */
const WAITS = {
  model: 'Read by the model from an email, so nothing has changed yet.',
  trip: 'This looks like the same flight, rescheduled.',
  edited: 'You set the time on this stop yourself, so it was not changed.',
  notion: 'Notion did not take the change yet.',
};

function BookingChange({ booking, owner, onChange }) {
  const { act } = useContext(EditContext);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const change = booking.change;
  if (!change) return null;
  if (change.state === 'applied') return <p className="trip-task-detail">{change.text}. The itinerary is updated.</p>;
  if (!owner) return null;
  const answer = async (apply) => {
    setBusy(true);
    setError('');
    try {
      await act(() => api.post(`/bookings/${booking.id}/change`, { apply }),
        apply ? `${booking.title}: the itinerary is updated` : `${booking.title}: the itinerary is left as it was`);
      onChange();
    } catch (err) {
      setError(err.message || 'Notion did not take it.');
    } finally {
      setBusy(false);
    }
  };
  const left = change.state === 'left';
  return (
    <div className="trip-confirm" role="group" aria-label={`A change to ${booking.title}`}>
      <p className="trip-task-detail"><strong>{change.text}</strong></p>
      <p className="trip-meta">{left ? 'You left the itinerary as it was.' : WAITS[change.reason]}</p>
      <div className="trip-actions">
        <button type="button" className={`btn${left ? '' : ' btn-primary'}`} onClick={() => answer(true)} disabled={busy}>
          {busy ? 'Saving…' : change.cancelled ? 'Mark the stop cancelled' : 'Update the itinerary'}
        </button>
        {!left && <button type="button" className="btn" onClick={() => answer(false)} disabled={busy}>Leave it</button>}
      </div>
      {error && <p className="trip-banner" role="alert">{error}</p>}
    </div>
  );
}

function BookingRow({ booking, status, owner, onChange }) {
  const f = booking.fields || {};
  const line = booking.kind === 'flight' ? flightLine(status) : null;
  const { act } = useContext(EditContext);
  const [error, setError] = useState('');
  // The list is read again after its Undo too, which left the row missing; and a refusal
  // is said, where nothing happened (review, Dec 24 2026).
  const unfile = () => {
    setError('');
    return act(() => api.post(`/bookings/${booking.id}/file`, { trip_id: null }), `${booking.title} is back in Unfiled`,
      () => api.post(`/bookings/${booking.id}/file`, { trip_id: booking.trip_id }).then(onChange))
      .then(onChange).catch((err) => setError(err.message || 'That did not save.'));
  };
  return (
    <li className="trip-task">
      <Chip tone={booking.cancelled ? 'critical' : 'dim'}>{booking.cancelled ? 'Cancelled' : bookingWhen(booking)}</Chip>
      <div className="trip-task-main">
        <p className="trip-task-name">{booking.title}</p>
        {f.confirmation && <p className="trip-task-detail">Confirmation <span className="trip-mono">{f.confirmation}</span></p>}
        {booking.kind === 'lodging' && f.address && <p className="trip-meta">{f.address}</p>}
        {line && <p className="trip-task-detail" role="status"><Chip tone={line.tone}>{line.text}</Chip></p>}
        <BookingChange booking={booking} owner={owner} onChange={onChange} />
        {owner && (
          <div className="trip-actions">
            <AddToItinerary booking={booking} onDone={onChange} />
            {booking.state !== 'added' && <button type="button" className="btn" onClick={unfile}>Not this trip</button>}
          </div>
        )}
        {error && <p className="trip-banner" role="alert">{error}</p>}
      </div>
    </li>
  );
}

function UnfiledRow({ booking, trips, onChange }) {
  const { act } = useContext(EditContext);
  const [choice, setChoice] = useState(booking.suggested_trip || '');
  const [error, setError] = useState('');
  const change = (send, words) => {
    setError('');
    return act(send, words, () => api.post(`/bookings/${booking.id}/file`, { trip_id: null }).then(onChange))
      .then(onChange).catch((err) => setError(err.message || 'That did not save.'));
  };
  const file = () => change(() => api.post(`/bookings/${booking.id}/file`, { trip_id: choice }), `${booking.title} is filed`);
  const dismiss = () => change(() => api.post(`/bookings/${booking.id}/dismiss`), `${booking.title} is left out`);
  const id = `trip-unfiled-${booking.id}`;
  return (
    <li className="trip-task">
      <Chip tone="dim">{bookingWhen(booking) || 'No date'}</Chip>
      <div className="trip-task-main">
        <p className="trip-task-name">{booking.title}</p>
        <p className="trip-meta">
          {booking.how === 'replaced' ? 'A newer booking under the same confirmation replaced this flight.'
            : booking.model ? 'Read by the model: check it before filing.'
              : 'Not matched to one trip by its dates and place.'}
          {booking.subject ? ` From “${booking.subject}”.` : ''}
        </p>
        <div className="trip-actions">
          <select id={id} aria-label={`Trip for ${booking.title}`} value={choice} onChange={(e) => setChoice(e.target.value)}>
            <option value="">Choose a trip…</option>
            {(trips || []).map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
          </select>
          <button type="button" className="btn" onClick={file} disabled={!choice}>File</button>
          <button type="button" className="btn" onClick={dismiss}>Leave it out</button>
        </div>
        {error && <p className="trip-banner" role="alert">{error}</p>}
      </div>
    </li>
  );
}

export function UnfiledTray({ version = 0, onChange }) {
  const [tray, setTray] = useState(null);
  const load = useCallback(() => {
    api.get('/bookings/unfiled').then((t) => setTray(Array.isArray(t?.bookings) ? t : { bookings: [], trips: [] }))
      .catch(() => setTray(null));
  }, []);
  useEffect(() => { load(); }, [load, version]);
  if (isPartner() || !tray || tray.bookings.length === 0) return null;
  const changed = () => { load(); onChange?.(); };
  return (
    <Fold id="unfiled" title="Unfiled" count={tray.bookings.length}>
      <p className="trip-dim">Confirmations from your Gmail label that need a trip. Nothing reaches Notion until you add it.</p>
      <ul className="trip-tasks">
        {tray.bookings.map((b) => <UnfiledRow key={b.id} booking={b} trips={tray.trips} onChange={changed} />)}
      </ul>
    </Fold>
  );
}

function FlightBudget({ budget, configured, reason }) {
  if (!configured) return <p className="trip-dim">{reason || 'Flight status is not configured.'}</p>;
  if (!budget) return null;
  const dollars = (c) => `$${(c / 100).toFixed(2)}`;
  return (
    <p className="trip-dim">
      Flight status from FlightAware: {dollars(budget.spent_cents)} of {dollars(budget.budget_cents)} this month
      ({budget.calls} {budget.calls === 1 ? 'call' : 'calls'}).
    </p>
  );
}

export default function Bookings() {
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [version, setVersion] = useState(0);
  const owner = !isPartner();
  useEffect(() => {
    let live = true;
    api.get('/bookings')
      .then((d) => { if (live) { setData(d && Array.isArray(d.bookings) ? d : { bookings: [], flights: {} }); setError(''); } })
      .catch((err) => { if (live) setError(err.message || 'Could not read the bookings.'); });
    return () => { live = false; };
  }, [version]);
  const refresh = () => setVersion((v) => v + 1);
  useBackOnline(refresh);
  const list = data?.bookings || [];
  const flights = data?.flights || {};
  return (
    <>
      <Fold id="bookings" title="From your email" count={list.length}>
        {error && <p className="trip-banner" role="alert">{error}</p>}
        {!error && list.length === 0 && (
          <p className="trip-dim">No flights or stays from your email yet. Give a flight or hotel confirmation the app’s Gmail label and it shows here.</p>
        )}
        {list.length > 0 && (
          <ul className="trip-tasks">
            {list.map((b) => (
              <BookingRow key={b.id} booking={b} status={statusFor(b, flights.flights)} owner={owner} onChange={refresh} />
            ))}
          </ul>
        )}
        {owner && data && <FlightBudget budget={flights.budget} configured={flights.configured} reason={flights.reason} />}
      </Fold>
      {owner && <UnfiledTray version={version} onChange={refresh} />}
    </>
  );
}
