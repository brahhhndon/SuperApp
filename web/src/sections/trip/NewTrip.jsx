import { useEffect, useId, useState } from 'react';
import Sheet from '../../shared/Sheet.jsx';
import { trip as api } from '../../shared/api.js';
import PlaceSearch from './PlaceSearch.jsx';
import { SetupStatus } from './SetupStatus.jsx';
import { isPartner } from '../../shared/viewer.js';

/**
 * Making a trip (the owner, 2026-11-11: new trips are made in the app, which makes the trip's Notion databases
 * from a template): where, two dates, and the app fills the rest from the place: its time zone, its currency and
 * a map pin, shown as fields that can still be changed. The server (apps/trip/creation.py) writes the trip's row
 * in Travel Plans at once and builds its page (about forty requests) in the background, so the sheet shows
 * its progress from the server's own steps, and a step that stopped can be retried or the trip put in the trash.
 * The time zone, currency and pin are required: a new trip never reads as Mexico City.
 */

const blank = () => ({ place: null, name: '', start: '', end: '', zone: '', currency: '', stay: null, language: '', units: '', private: false });
const CODE = /^[A-Za-z]{3}$/;
const uuid = () => globalThis.crypto?.randomUUID?.() || `${Date.now()}-${Math.random().toString(36).slice(2)}`;

export default function NewTrip({ open, onClose, onDone, onTrashed, today }) {
  const [f, setF] = useState(blank);
  const [phase, setPhase] = useState('form');                 // form | working | failed
  const [tripId, setTripId] = useState(null);
  const [setup, setSetup] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  // One request id for this sheet: a Create tapped twice, or retried after a lost answer, is the same trip.
  const [requestId] = useState(uuid);
  const id = useId();
  const set = (patch) => setF((v) => ({ ...v, ...patch }));

  const pin = f.stay || f.place;
  const ordered = f.start && f.end && f.end >= f.start;
  const ready = Boolean(f.name.trim() && ordered && f.zone.trim() && CODE.test(f.currency.trim()) && pin);

  const pickPlace = (r) => setF((v) => ({
    ...v, place: r, name: v.name && v.name !== v.place?.name ? v.name : r.name, zone: r.timezone, currency: r.currency || '',
  }));
  const partner = isPartner();

  const create = async (event) => {
    event.preventDefault();
    if (!ready) return;
    setBusy(true);
    setError('');
    try {
      const home = { lat: pin.lat, lon: pin.lon, label: f.stay ? f.stay.name : f.place.name, address: f.stay ? f.stay.label : null };
      const made = await api.post('/trips', {
        request_id: requestId, name: f.name.trim(), start: f.start, end: f.end, where: f.place?.label || f.name.trim(),
        city: f.place?.name || f.name.trim(), timezone: f.zone.trim(), currency: f.currency.trim().toUpperCase(), home,
        ...(f.place?.country_code ? { country: f.place.country_code } : {}),
        ...(f.language.trim() ? { language: f.language.trim() } : {}),
        ...(f.units ? { units: f.units } : {}),
        ...(f.private && !partner ? { private: true } : {}),
      });
      setTripId(made.id);
      setSetup(made.setup);
      setPhase(made.setup?.state === 'failed' ? 'failed' : 'working');
    } catch (err) {
      setError(err.message || 'The trip could not be made.');
    } finally {
      setBusy(false);
    }
  };

  // While it is made: look at the list every second and a half, until it is done or a step stops.
  useEffect(() => {
    if (phase !== 'working' || !tripId) return undefined;
    let live = true;
    let timer;
    const tick = async () => {
      try {
        const list = await api.get('/trips', { params: { today } });
        if (!live) return;
        const item = list.trips.find((t) => t.id === tripId);
        if (item) setSetup(item.setup);
        if (item && (!item.setup || item.setup.state === 'done')) { onDone(item, list); return; }
        if (item?.setup?.state === 'failed') { setPhase('failed'); return; }
      } catch { /* a missed look; the next one tries again */ }
      if (live) timer = setTimeout(tick, 1500);
    };
    timer = setTimeout(tick, 600);
    return () => { live = false; clearTimeout(timer); };
  }, [phase, tripId, today, onDone]);

  const retry = async () => {
    setBusy(true);
    setError('');
    try {
      const again = await api.post(`/trips/${encodeURIComponent(tripId)}/setup`);
      setSetup(again.setup);
      setPhase(again.setup?.state === 'failed' ? 'failed' : 'working');
    } catch (err) {
      setError(err.message || 'It could not be tried again.');
    } finally {
      setBusy(false);
    }
  };

  const trash = async () => {
    setBusy(true);
    setError('');
    try {
      await api.post(`/trips/${encodeURIComponent(tripId)}/trash`);
      onTrashed(f.name.trim());
    } catch (err) {
      setError(err.message || 'It could not be moved to the trash.');
      setBusy(false);
    }
  };

  return (
    <Sheet open={open} onClose={onClose} scope="section-trip" title="New trip" closeLabel="Close new trip">
      {phase === 'form' ? (
        <form className="trip-edit-form" onSubmit={create} aria-label="New trip">
          {/* Retyping the line after a pick drops the pick: Create would send Paris's pin and zone under "Lyon" (review L2). */}
          <PlaceSearch label="Where" placeholder="Paris, Lisbon, Kyoto…" onPick={pickPlace}
            onText={(t) => setF((v) => (v.place && t.trim() !== v.place.label ? { ...v, place: null } : v))}
            hint="Start typing a city. Its time zone, currency and map pin fill in below." />
          <label className="trip-field" htmlFor={`${id}-name`}>
            <span className="trip-key">Name</span>
            <input id={`${id}-name`} type="text" autoComplete="off" maxLength={120} value={f.name} onChange={(e) => set({ name: e.target.value })} />
          </label>
          <div className="trip-pair">
            <label className="trip-field" htmlFor={`${id}-start`}>
              <span className="trip-key">First day</span>
              <input id={`${id}-start`} type="date" value={f.start}
                onChange={(e) => set({ start: e.target.value, end: f.end && f.end >= e.target.value ? f.end : e.target.value })} />
            </label>
            <label className="trip-field" htmlFor={`${id}-end`}>
              <span className="trip-key">Last day</span>
              <input id={`${id}-end`} type="date" min={f.start || undefined} value={f.end} onChange={(e) => set({ end: e.target.value })} />
            </label>
          </div>
          {f.start && f.end && !ordered && <p className="trip-error" role="alert">The last day comes before the first.</p>}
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
          {f.place && !f.place.currency && <p className="trip-meta">The currency of {f.place.country || 'that place'} is not known here: type it as a three-letter code, like EUR.</p>}
          <div className="trip-pair">
            <label className="trip-field" htmlFor={`${id}-language`}>
              <span className="trip-key">Language (optional)</span>
              <input id={`${id}-language`} type="text" autoComplete="off" maxLength={40} value={f.language} placeholder={f.place?.country ? `Set from ${f.place.country}` : 'Spanish'}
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
          <p className="trip-meta">Language is for menus, phrases and local help. Leave both alone and they follow the country.</p>
          {/* A hotel or an address near the city picked above (Google Places with a key, else OpenStreetMap). */}
          <PlaceSearch label="Where you're staying (optional)" placeholder="A hotel or an address" kind="stay" near={f.place}
            hint={f.stay ? 'Leave by, distances and the weather start from here.' : 'Without it the map pin is the city.'} onPick={(r) => set({ stay: r })}
            onText={(t) => setF((v) => (v.stay && t.trim() !== v.stay.label ? { ...v, stay: null } : v))} />
          {f.place && <p className="trip-meta">{f.stay ? 'Home base' : 'Map pin'}: {pin.lat.toFixed(3)}, {pin.lon.toFixed(3)}</p>}
          {!partner && (
            <label className="trip-check" htmlFor={`${id}-private`}>
              <input id={`${id}-private`} type="checkbox" checked={f.private} onChange={(e) => set({ private: e.target.checked })} />
              <span>Plan this privately. Your partner will not see it, its stops, or its spending.</span>
            </label>
          )}
          <div className="trip-actions">
            <button type="submit" className="btn btn-primary" disabled={!ready || busy}>{busy ? 'Making the trip…' : 'Create the trip'}</button>
          </div>
          {!ready && f.place && <p className="trip-meta">{[
            !f.name.trim() && 'a name', !ordered && 'two dates', !f.zone.trim() && 'a time zone', !CODE.test(f.currency.trim()) && 'a currency',
          ].filter(Boolean).map((x, i, all) => (i ? (i === all.length - 1 ? ' and ' : ', ') : 'Still needed: ') + x).join('')}.</p>}
          {error && <p className="trip-error" role="alert">{error}</p>}
        </form>
      ) : (
        <div className="trip-setup-card">
          <p className="trip-sub">{f.name.trim() || 'Your trip'}</p>
          <SetupStatus setup={setup || { state: 'running', step: 'row', done: 0, total: 10 }} onRetry={retry} onTrash={trash} busy={busy} error={error} />
          {phase === 'working' && (
            <p className="trip-dim">You can close this. The trip finishes in the background and shows under Coming up when it is ready.</p>
          )}
        </div>
      )}
    </Sheet>
  );
}
