import { useId, useState } from 'react';
import Sheet from '../../shared/Sheet.jsx';
import { trip as api } from '../../shared/api.js';
import PlaceSearch from './PlaceSearch.jsx';
import { isPartner } from '../../shared/viewer.js';

/**
 * Changing a trip (the owner, 2026-11-11): its name, dates, time zone, currency and home pin. Written to the
 * trip's row in Travel Plans first, then kept (PATCH /trips/{id}, apps/trip/creation.py). New dates add a Trip
 * days row for each new date and put the rows of dates that left in Notion's trash; a stop on a date that left
 * is never deleted, it stays in the Itinerary to be moved. A trip the app made can be moved to the trash, the
 * databases it made and its row, after one more tap; one found in Notion is changed here but kept there.
 * Never Mexico City: the screen is not offered for it.
 */
const CODE = /^[A-Za-z]{3}$/;

/**
 * What the changed fields were, to write back for Undo. A home pin the trip never had cannot be written back (the
 * server will not clear one), so it is left out of the undo.
 */
export function backTo(trip, changes) {
  const s = trip.settings || {};
  const was = { name: trip.name, start: trip.start, end: trip.end, timezone: s.timezone, currency: s.currency, language: s.language, units: s.units };
  const back = {};
  Object.keys(changes).forEach((key) => {
    if (key === 'home') {
      if (s.home && s.home.lat != null && s.home.lon != null) {
        // The address only when the list knows it: with no `address` key the server keeps the row's own (review2 L4).
        back.home = { lat: s.home.lat, lon: s.home.lon, label: s.home.label || null, ...(s.home.address ? { address: s.home.address } : {}) };
      }
    } else if (key === 'private') {
      back.private = Boolean(trip.private);
    } else if (was[key]) {
      back[key] = was[key];
    } else if (key === 'language' || key === 'units') {
      back[key] = '';                                          // it was blank, and the server takes a blank for these two
    }
  });
  return back;
}

export default function EditTrip({ open, onClose, trip, onSaved, onTrashed }) {
  const s = trip.settings || {};
  const [f, setF] = useState({ name: trip.name || '', start: trip.start || '', end: trip.end || '', zone: s.timezone || '', currency: s.currency || '', language: s.language || '', units: s.units || '', private: Boolean(trip.private) });
  const partner = isPartner();
  const [home, setHome] = useState(null);                       // a pick that replaces the pin
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [sure, setSure] = useState(false);
  const id = useId();
  const set = (patch) => setF((v) => ({ ...v, ...patch }));

  const ordered = !f.start || !f.end || f.end >= f.start;
  const changes = {};
  if (f.name.trim() && f.name.trim() !== trip.name) changes.name = f.name.trim();
  if (f.start && f.start !== trip.start) changes.start = f.start;
  if (f.end && f.end !== trip.end) changes.end = f.end;
  if (f.zone.trim() && f.zone.trim() !== (s.timezone || '')) changes.timezone = f.zone.trim();
  if (CODE.test(f.currency.trim()) && f.currency.trim().toUpperCase() !== (s.currency || '')) changes.currency = f.currency.trim().toUpperCase();
  // These two may go back to nothing: the trip then reads them from its country.
  if (f.language.trim() !== (s.language || '')) changes.language = f.language.trim();
  if (f.units !== (s.units || '')) changes.units = f.units;
  if (!partner && f.private !== Boolean(trip.private)) changes.private = f.private;
  if (home) changes.home = { lat: home.lat, lon: home.lon, label: home.name, address: home.label };
  const changed = Object.keys(changes).length > 0;
  const valid = ordered && (!f.currency.trim() || CODE.test(f.currency.trim()));

  const save = async (event) => {
    event.preventDefault();
    if (!changed || !valid) return;
    setBusy(true);
    setError('');
    try {
      const answer = await api.patch(`/trips/${encodeURIComponent(trip.id)}`, changes);
      onSaved(trip, changes, backTo(trip, changes), answer);
    } catch (err) {
      setError(err.message || 'The change could not be saved.');
      setBusy(false);
    }
  };

  const trash = async () => {
    setBusy(true);
    setError('');
    try {
      const answer = await api.post(`/trips/${encodeURIComponent(trip.id)}/trash`);
      onTrashed(trip.name, answer);
    } catch (err) {
      setError(err.message || 'It could not be moved to the trash.');
      setBusy(false);
    }
  };

  return (
    <Sheet open={open} onClose={onClose} scope="section-trip" title={`Change ${trip.name}`} closeLabel="Close">
      <form className="trip-edit-form" onSubmit={save} aria-label={`Change ${trip.name}`}>
        <label className="trip-field" htmlFor={`${id}-name`}>
          <span className="trip-key">Name</span>
          <input id={`${id}-name`} type="text" autoComplete="off" maxLength={120} value={f.name} onChange={(e) => set({ name: e.target.value })} />
        </label>
        <div className="trip-pair">
          <label className="trip-field" htmlFor={`${id}-start`}>
            <span className="trip-key">First day</span>
            <input id={`${id}-start`} type="date" value={f.start} onChange={(e) => set({ start: e.target.value })} />
          </label>
          <label className="trip-field" htmlFor={`${id}-end`}>
            <span className="trip-key">Last day</span>
            <input id={`${id}-end`} type="date" min={f.start || undefined} value={f.end} onChange={(e) => set({ end: e.target.value })} />
          </label>
        </div>
        {!ordered && <p className="trip-error" role="alert">The last day comes before the first.</p>}
        {(changes.start || changes.end) && trip.setup?.by_app && (
          <p className="trip-meta">New dates get a row in Trip days, and the rows of days that leave go to the trash. A stop on a day that leaves is kept: move it in the Itinerary.</p>
        )}
        <div className="trip-pair">
          <label className="trip-field" htmlFor={`${id}-zone`}>
            <span className="trip-key">Time zone</span>
            <input id={`${id}-zone`} type="text" autoComplete="off" value={f.zone} placeholder="Europe/Paris" onChange={(e) => set({ zone: e.target.value })} />
          </label>
          <label className="trip-field" htmlFor={`${id}-currency`}>
            <span className="trip-key">Currency</span>
            <input id={`${id}-currency`} type="text" autoComplete="off" value={f.currency} maxLength={3} placeholder="EUR"
              onChange={(e) => set({ currency: e.target.value.toUpperCase() })} />
          </label>
        </div>
        <div className="trip-pair">
          <label className="trip-field" htmlFor={`${id}-language`}>
            <span className="trip-key">Language</span>
            <input id={`${id}-language`} type="text" autoComplete="off" maxLength={40} value={f.language} placeholder="Spanish"
              onChange={(e) => set({ language: e.target.value })} />
          </label>
          <label className="trip-field" htmlFor={`${id}-units`}>
            <span className="trip-key">Temperatures</span>
            <select id={`${id}-units`} value={f.units} onChange={(e) => set({ units: e.target.value })}>
              <option value="">Automatic</option>
              <option value="metric">Celsius</option>
              <option value="imperial">Fahrenheit</option>
            </select>
          </label>
        </div>
        {!partner && (
          <label className="trip-check" htmlFor={`${id}-private`}>
            <input id={`${id}-private`} type="checkbox" checked={f.private} onChange={(e) => set({ private: e.target.checked })} />
            <span>Planned privately. Your partner does not see this trip, its stops or its spending.</span>
          </label>
        )}
        <PlaceSearch label="Home base" placeholder="A hotel, an address or a city" onPick={setHome} kind="stay"
          near={s.home?.lat != null && s.home?.lon != null ? { lat: s.home.lat, lon: s.home.lon, name: trip.name, timezone: s.timezone } : null}
          onText={(t) => setHome((h) => (h && t.trim() !== h.label ? null : h))}
          hint={home ? `The map pin will be ${home.label}.` : s.home?.label ? `Now: ${s.home.label}.` : 'No pin yet.'} />
        <div className="trip-actions">
          <button type="submit" className="btn btn-primary" disabled={!changed || !valid || busy}>{busy ? 'Saving…' : 'Save'}</button>
        </div>
        {error && <p className="trip-error" role="alert">{error}</p>}
        {trip.setup?.by_app && (
          <div className="trip-danger">
            {sure ? (
              <>
                <p className="trip-meta">This moves the trip's page databases and its row in Travel Plans to Notion's trash, where they can be restored. Continue?</p>
                <div className="trip-actions">
                  <button type="button" className="btn" onClick={trash} disabled={busy}>Yes, move it to the trash</button>
                  <button type="button" className="btn" onClick={() => setSure(false)} disabled={busy}>No, keep it</button>
                </div>
              </>
            ) : (
              <button type="button" className="btn" onClick={() => setSure(true)} disabled={busy}>Move this trip to the trash</button>
            )}
          </div>
        )}
      </form>
    </Sheet>
  );
}
