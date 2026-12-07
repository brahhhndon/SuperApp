import { useContext, useState } from 'react';
import { trip as api } from '../../shared/api.js';
import { EditContext } from './editing.js';
import { dayLabel } from './lib.js';

/**
 * What can be done with a place: save it (♥, which is Notion's "Want to go",
 * so it is the same on both phones), add it to a day, or mark it Been or Skip.
 * Each one is written to Notion at once.
 */
export default function PlaceActions({ place }) {
  const { act, tripDays } = useContext(EditContext);
  const [adding, setAdding] = useState(false);
  const [day, setDay] = useState(tripDays[0] || '');
  const [clock, setClock] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  const run = async (fn) => {
    setBusy(true);
    setError('');
    try {
      await fn();
      setAdding(false);
    } catch (err) {
      setError(err.message || 'That did not save.');
    } finally {
      setBusy(false);
    }
  };

  const add = () => run(() => act(
    async () => api.post('/stops', { place_id: place.id, day, clock: clock || null }),
    `Added ${place.name} to ${dayLabel(day)}`,
    (created) => api.del(`/stops/${created.id}`),
  ));

  const mark = (status) => {
    const before = place.status || null;
    const next = place.status === status ? null : status;
    return run(() => act(
      async () => api.post(`/places/${place.id}/status`, { status: next }),
      next === 'Want to go' ? `Saved ${place.name}` : next ? `${place.name}: ${next}` : `${place.name}: cleared`,
      () => api.post(`/places/${place.id}/status`, { status: before }),
    ));
  };

  return (
    <div className="trip-edit">
      {adding ? (
        <div className="trip-edit-form" role="group" aria-label={`Add ${place.name} to a day`}>
          <label className="trip-field">
            <span className="trip-key">Day</span>
            <select value={day} onChange={(e) => setDay(e.target.value)}>
              {tripDays.map((d) => <option key={d} value={d}>{dayLabel(d)}</option>)}
            </select>
          </label>
          <label className="trip-field">
            <span className="trip-key">Time (optional)</span>
            <input type="time" value={clock} onChange={(e) => setClock(e.target.value)} />
          </label>
          <div className="trip-actions">
            <button type="button" className="btn btn-primary" onClick={add} disabled={busy || !day}>
              {busy ? 'Adding…' : 'Add to the plan'}
            </button>
            <button type="button" className="btn" onClick={() => setAdding(false)} disabled={busy}>
              Cancel
            </button>
          </div>
        </div>
      ) : (
        <div className="trip-actions">
          <button type="button" className="btn"
            aria-pressed={place.status === 'Want to go'} onClick={() => mark('Want to go')} disabled={busy}>
            <span aria-hidden="true">{place.status === 'Want to go' ? '♥' : '♡'}</span> {place.status === 'Want to go' ? 'Saved' : 'Save'}
          </button>
          <button type="button" className="btn" onClick={() => setAdding(true)} disabled={!tripDays.length}>
            Add to a day
          </button>
          <button type="button" className="btn"
            aria-pressed={place.status === 'Been'} onClick={() => mark('Been')} disabled={busy}>
            Been
          </button>
          <button type="button" className="btn"
            aria-pressed={place.status === 'Skip'} onClick={() => mark('Skip')} disabled={busy}>
            Skip
          </button>
        </div>
      )}
      {error && <p className="trip-meta" role="alert">{error}</p>}
    </div>
  );
}
