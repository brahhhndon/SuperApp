import { useContext, useId, useState } from 'react';
import { trip as api } from '../../shared/api.js';
import { PLACE_TYPES, STOP_KINDS } from './addOptions.js';
import { EditContext } from './editing.js';
import { dayLabel } from './lib.js';

/**
 * Under a day's stops: add one (a stop of its own, or a place that goes in the research), each written
 * straight to Notion with Undo (the owner, 2026-11-11: a new trip starts with its days and nothing on
 * them). On a day with nothing yet it says so calmly and leads with the buttons; on a day that has stops
 * they are quiet text links. A stop is the day's own; a place goes into Places, where Explore and the map
 * read it and "Add to a day" can put it on a day later.
 */
export default function AddToDay({ day, empty = false }) {
  const { act } = useContext(EditContext);
  const [open, setOpen] = useState(null);                       // null | 'stop' | 'place'
  const [fields, setFields] = useState({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const id = useId();
  const set = (patch) => setFields((f) => ({ ...f, ...patch }));
  const close = () => { setOpen(null); setFields({}); setError(''); };

  const submit = async (event) => {
    event.preventDefault();
    const name = (fields.name || '').trim();
    if (!name) { setError('Give it a name.'); return; }
    setBusy(true);
    setError('');
    try {
      if (open === 'stop') {
        await act(
          async () => api.post('/stops', { day, name, kind: fields.kind || 'Do', clock: fields.clock || null, notes: fields.notes || null }),
          `Added ${name} to ${dayLabel(day)}`,
          (created) => api.del(`/stops/${created.id}`),
        );
      } else {
        await act(
          async () => api.post('/places', { name, kind: fields.kind || 'Other', address: fields.address || null, notes: fields.notes || null }),
          `Added ${name} to the places`,
          (created) => api.del(`/places/${created.id}`),
        );
      }
      close();
    } catch (err) {
      setError(err.message || 'That did not save.');
    } finally {
      setBusy(false);
    }
  };

  const kinds = open === 'stop' ? STOP_KINDS : PLACE_TYPES;
  return (
    <div className="trip-add" data-empty={empty || undefined}>
      {empty && <p className="trip-dim">Nothing is planned for this day yet.</p>}
      {open ? (
        <form className="trip-edit-form" onSubmit={submit} aria-label={open === 'stop' ? `Add a stop to ${dayLabel(day)}` : 'Add a place'}>
          <label className="trip-field" htmlFor={`${id}-name`}>
            <span className="trip-key">{open === 'stop' ? 'Stop' : 'Place'}</span>
            <input id={`${id}-name`} type="text" autoComplete="off" value={fields.name || ''} maxLength={200}
              placeholder={open === 'stop' ? 'Louvre, dinner at Le Comptoir…' : 'A café, a museum, a market…'}
              onChange={(e) => set({ name: e.target.value })} />
          </label>
          <label className="trip-field" htmlFor={`${id}-kind`}>
            <span className="trip-key">{open === 'stop' ? 'Kind' : 'Type'}</span>
            <select id={`${id}-kind`} value={fields.kind || (open === 'stop' ? 'Do' : 'Other')} onChange={(e) => set({ kind: e.target.value })}>
              {kinds.map((k) => <option key={k} value={k}>{k}</option>)}
            </select>
          </label>
          {open === 'stop' ? (
            <label className="trip-field" htmlFor={`${id}-clock`}>
              <span className="trip-key">Time (optional)</span>
              <input id={`${id}-clock`} type="time" value={fields.clock || ''} onChange={(e) => set({ clock: e.target.value })} />
            </label>
          ) : (
            <label className="trip-field" htmlFor={`${id}-address`}>
              <span className="trip-key">Address (optional)</span>
              <input id={`${id}-address`} type="text" autoComplete="off" value={fields.address || ''} maxLength={200}
                onChange={(e) => set({ address: e.target.value })} />
            </label>
          )}
          <label className="trip-field" htmlFor={`${id}-notes`}>
            <span className="trip-key">Notes (optional)</span>
            <input id={`${id}-notes`} type="text" autoComplete="off" value={fields.notes || ''} onChange={(e) => set({ notes: e.target.value })} />
          </label>
          <div className="trip-actions">
            <button type="submit" className="btn btn-primary" disabled={busy}>{busy ? 'Adding…' : open === 'stop' ? 'Add the stop' : 'Add the place'}</button>
            <button type="button" className="btn" onClick={close} disabled={busy}>Cancel</button>
          </div>
          {error && <p className="trip-meta" role="alert">{error}</p>}
        </form>
      ) : (
        <div className="trip-actions">
          <button type="button" className={empty ? 'btn btn-primary' : 'btn'} onClick={() => setOpen('stop')}>Add a stop</button>
          <button type="button" className="btn" onClick={() => setOpen('place')}>Add a place</button>
        </div>
      )}
    </div>
  );
}
