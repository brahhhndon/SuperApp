import { useContext, useState } from 'react';
import { trip as api } from '../../shared/api.js';
import { EditContext } from './editing.js';
import { dayLabel, localIso } from './lib.js';

function platformOf(link) {
  if (/resy\.com/i.test(link || '')) return 'Resy';
  if (/opentable\./i.test(link || '')) return 'OpenTable';
  if (/sevenrooms\.com/i.test(link || '')) return 'SevenRooms';
  if (/exploretock\.com/i.test(link || '')) return 'Tock';
  return 'the booking site';
}

/**
 * Check a night: ask the place's booking platform what is open, once, when
 * pressed. It never books and never signs in (core/availability.py); the
 * answer is also written to the place's "Last check" in Notion.
 *
 * Only shown for a link the server says it can ask (`place.live_check`). The
 * latest answer shows even when the link no longer can. `night` picks the
 * night it starts on (a stop's own day); any remaining night can be chosen.
 */
export default function LiveCheck({ place, night }) {
  const { tripDays } = useContext(EditContext);
  const today = localIso();
  const nights = tripDays.filter((d) => d >= today);
  const [day, setDay] = useState(nights.includes(night) ? night : nights[0] || '');
  const [party, setParty] = useState(2);
  const [busy, setBusy] = useState(false);
  const [answer, setAnswer] = useState(null);
  const [error, setError] = useState('');

  // His partner runs it too (2026-11-14); the server answers a place of a trip hidden from her as a 404.
  if (!place.live_check && !place.last_check) return null;

  const ask = async () => {
    setBusy(true);
    setError('');
    try {
      setAnswer(await api.post(`/places/${place.id}/live`, { date: day, party: Number(party) }));
    } catch (err) {
      setError(err.message || 'The check did not finish.');
    } finally {
      setBusy(false);
    }
  };

  const latest = answer?.last_check || place.last_check;
  const platform = platformOf(place.booking_link);

  return (
    <div className="trip-edit" aria-live="polite">
      {place.live_check && nights.length > 0 && (
        <div className="trip-edit-form" role="group" aria-label={`Check a night at ${place.name}`}>
          <div className="trip-live-row">
            <label className="trip-field">
              <span className="trip-key">Night</span>
              <select value={day} onChange={(e) => setDay(e.target.value)} disabled={busy}>
                {nights.map((d) => <option key={d} value={d}>{dayLabel(d)}</option>)}
              </select>
            </label>
            <label className="trip-field trip-live-party">
              <span className="trip-key">People</span>
              <input type="number" min="1" max="20" inputMode="numeric" value={party}
                onChange={(e) => setParty(e.target.value)} disabled={busy} />
            </label>
          </div>
          <div className="trip-actions">
            <button type="button" className="btn btn-primary" onClick={ask}
              disabled={busy || !day || !(Number(party) >= 1 && Number(party) <= 20)}>
              {busy ? `Asking ${platform}…` : 'Check now'}
            </button>
          </div>
          {answer && (
            <p className="trip-live-answer">
              {answer.listed === false
                ? <>Not bookable on {answer.platform_name}: {answer.note}</>
                : answer.slots.length
                  ? <>Open on {dayLabel(answer.date)} for {answer.party}: <strong>{answer.summary}</strong></>
                  : <>Nothing open on {dayLabel(answer.date)} for {answer.party}.{answer.note ? ` ${answer.platform_name}: ${answer.note}` : ''}</>}
              {!answer.saved_to_notion && <span className="trip-dim"> (Notion wasn't updated.)</span>}
            </p>
          )}
          {error && <p className="trip-meta" role="alert">{error}</p>}
          <p className="trip-meta">Looks only — it never books. Tables move, so check again before you count on it.</p>
        </div>
      )}
      {latest && !answer && <p className="trip-meta">Last check: {latest}</p>}
    </div>
  );
}

/**
 * Check a night on a stop in the day plan, for the first of its places whose
 * link can be asked, starting on the stop's own day. Not on a booked stop:
 * the table is already held.
 */
export function StopLiveCheck({ stop }) {
  if (stop.booking?.status === 'booked' || (stop.booking_state || '').toLowerCase() === 'booked') return null;
  const place = (stop.places || []).find((p) => p.live_check);
  if (!place) return null;
  return <LiveCheck place={place} night={stop.date} />;
}
