import { useContext, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { trip as api } from '../../shared/api.js';
import { useBackCloses } from '../../shared/useBackCloses.js';
import { useFullScreenDialog } from '../../shared/useFullScreenDialog.js';
import { getActiveTrip } from '../../shared/api.js';
import { ago, recallPlaces, recallPlan, rememberPlaces, tripKey, zonedNow } from './lib.js';
import { Chip, Fold } from './parts.jsx';
import { viewerStorage } from '../../shared/viewer.js';
import { TripConfigContext } from './tripConfig.js';

/**
 * Two helpers for a city with patchy signal (docs/specs/trip.md, "Helpers"
 * and "Offline pack").
 *
 *   OfflineCard   the T−3 checklist: what this phone already holds (the plan,
 *                 the places, the confirmation numbers), one button to save
 *                 what is missing, and the step only you can do (Apple Maps'
 *                 offline map). "Ready offline" when the phone has it all.
 *   ShowDriver    a place's address in Spanish, full screen, in type a driver
 *                 can read through a window. From the saved plan, so it works
 *                 with no signal.
 *
 * The app's own map is not in the pack: its tiles are OpenStreetMap's, whose
 * policy forbids bulk downloading, and Apple Maps' offline map already gives
 * offline directions. Said on the card rather than half-done.
 */

const FRESH_MS = 3 * 24 * 60 * 60 * 1000;
const MAPS_KEY = 'trip.offline.maps.v1';

function fresh(stamp, now) {
  const at = Date.parse(stamp || '');
  return Number.isFinite(at) && now - at < FRESH_MS;
}

/** What the phone holds, read from what the Trip screen already saves. */
export function offlineStatus(now = Date.now(), storage = viewerStorage()) {
  const plan = recallPlan(storage);
  const places = recallPlaces(storage);
  const stops = (plan?.plan?.days || []).flatMap((d) => d.stops || []);
  let maps = false;
  try { maps = storage?.getItem(tripKey(MAPS_KEY)) === 'yes'; } catch { /* a convenience */ }
  const status = {
    plan: plan?.saved && fresh(plan.saved, now) ? plan.saved : null,
    places: places?.saved && fresh(places.saved, now) ? { saved: places.saved, count: places.places.length } : null,
    // When a copy too old to count as ready was saved: it still opens with no signal, so it is not "not saved".
    oldPlan: plan?.saved && !fresh(plan.saved, now) ? plan.saved : null,
    oldPlaces: places?.saved && !fresh(places.saved, now) ? places.saved : null,
    confirmations: stops.filter((s) => s.confirmation).length,
    // Tickets are files Notion signs for an hour: nothing on this phone, so the card says so.
    tickets: stops.filter((s) => s.tickets > 0).map((s) => ({ id: s.id, name: s.name, date: s.date }))
      .filter((s) => !s.date || s.date >= zonedNow(plan?.plan?.trip?.timezone, new Date(now)).iso),
    maps,
  };
  return { ...status, ready: Boolean(status.plan && status.places) };
}

function Row({ done, children }) {
  return (
    <li className={`trip-offline-row${done ? ' is-done' : ''}`}>
      <span className="trip-offline-mark" aria-hidden="true">{done ? '✓' : '○'}</span>
      <span>{children}</span>
    </li>
  );
}

export function OfflineCard({ city = 'the city', timezone }) {
  const { isDefault, spanish } = useContext(TripConfigContext);        // Show driver is the Spanish card: Mexico City's trip only (review2 L1)
  const [status, setStatus] = useState(() => offlineStatus());
  // Open when it opened not ready, and stays so once it is: closing under
  // your thumb as the places save would hide the answer.
  const [startOpen] = useState(() => !status.ready);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  const saveNow = () => {
    setSaving(true);
    setError('');
    const clock = zonedNow(timezone);
    const at = getActiveTrip();                                  // kept as the trip it was asked for (review M1)
    api.get('/places', { params: { date: clock.iso, minute: clock.minute } })
      .then((body) => {
        rememberPlaces(Array.isArray(body?.places) ? body.places : [], undefined, at);
        setStatus(offlineStatus());
      })
      .catch((err) => setError(err.message || 'Could not save the places. Try again with a signal.'))
      .finally(() => setSaving(false));
  };

  const markMaps = (yes) => {
    try { viewerStorage()?.setItem(tripKey(MAPS_KEY), yes ? 'yes' : 'no'); } catch { /* a convenience */ }
    setStatus(offlineStatus());
  };

  const mapsUrl = `https://maps.apple.com/?q=${encodeURIComponent(city)}`;
  return (
    <Fold id="offline" title="Offline" defaultOpen={startOpen}
      aside={status.ready
        ? <Chip tone={status.tickets.length ? 'dim' : 'positive'}>{status.tickets.length ? 'Ready, except tickets' : 'Ready offline'}</Chip>
        : <Chip tone="warning">Not ready</Chip>}>
      <ul className="trip-offline">
        <Row done={Boolean(status.plan)}>
          {status.plan ? `The plan is on this phone, saved ${ago(status.plan)}.`
            : status.oldPlan ? `The plan on this phone was saved ${ago(status.oldPlan)} and may be out of date: open Plan with a signal.`
              : 'The plan is not saved yet: open Plan once with a signal.'}
        </Row>
        <Row done={Boolean(status.places)}>
          {status.places
            ? `${status.places.count} places are on this phone, saved ${ago(status.places.saved)}.`
            : status.oldPlaces ? `The places on this phone were saved ${ago(status.oldPlaces)} and may be out of date.`
              : 'The places are not saved yet.'}
          {!status.places && (
            <button type="button" className="btn btn-primary" onClick={saveNow} disabled={saving}>
              {saving ? 'Saving…' : 'Save places now'}
            </button>
          )}
        </Row>
        <Row done={status.confirmations > 0}>
          {status.confirmations
            ? `${status.confirmations} confirmation ${status.confirmations === 1 ? 'number is' : 'numbers are'} in the saved plan.`
            : 'No confirmation numbers in the plan yet.'}
        </Row>
        {status.tickets.length > 0 && (
          <Row>
            Tickets need a connection: they are not saved with the plan. Before you go, open them and save each to
            this phone (Share, then Save to Files or Photos): {status.tickets.map((t) => t.name).join(', ')}.
          </Row>
        )}
        {(isDefault || spanish) && <Row done>Show driver works with no signal: open a place and tap Show driver.</Row>}
        <Row done={status.maps}>
          Download {city} in Apple Maps for offline directions: in Maps, your photo, Offline Maps, Download New Map.{' '}
          <a className="trip-inline" href={mapsUrl} target="_blank" rel="noopener noreferrer">Open Apple Maps</a>
          <label className="trip-offline-check">
            <input type="checkbox" checked={status.maps} onChange={(e) => markMaps(e.target.checked)} />
            Done
          </label>
        </Row>
      </ul>
      {error && <p className="trip-banner" role="alert">{error}</p>}
      <p className="trip-dim">
        This screen&rsquo;s map needs a signal: its tiles are OpenStreetMap&rsquo;s, which can&rsquo;t be downloaded in bulk.
      </p>
    </Fold>
  );
}

/** "Calle Ejemplo 123, Depto 3, Condesa, 06100 CDMX" → what to read out, line by line. */
export function driverLines(place) {
  const name = place?.name || '';
  const address = String(place?.address || '').trim();
  const area = place?.neighborhood || '';
  const colonia = area && !address.toLowerCase().includes(area.toLowerCase()) ? `Colonia ${area}` : '';
  return { name, address, colonia, landmark: place?.landmark || place?.cross_streets || '' };
}

export function ShowDriver({ place, onClose }) {
  const open = Boolean(place);
  const done = useRef(null);
  useBackCloses(open, onClose);
  // Focus on Done, so the keyboard and VoiceOver land in the card.
  const box = useFullScreenDialog({ open, onClose, initialFocus: done });
  if (!open) return null;
  const { name, address, colonia, landmark } = driverLines(place);
  // Over the whole screen, not inside the place sheet that opened it: a
  // moving sheet would hold a fixed layer to its own box.
  return createPortal(
    <div className="section-trip">
    <div className="trip-driver" ref={box} tabIndex={-1} role="dialog" aria-modal="true" aria-label={`For the driver: ${name}`} lang="es">
      <p className="trip-driver-ask">Por favor, lléveme a:</p>
      <p className="trip-driver-name">{name}</p>
      {address && <p className="trip-driver-address">{address}</p>}
      {colonia && <p className="trip-driver-area">{colonia}</p>}
      {landmark && <p className="trip-driver-area">Cerca de {landmark}</p>}
      <p className="trip-driver-thanks">Gracias</p>
      <button type="button" className="btn btn-primary trip-driver-close" lang="en" ref={done} onClick={onClose}>Done</button>
    </div>
    </div>,
    globalThis.document.body,
  );
}
