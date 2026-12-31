/** The More tab’s cards: the calendar, directions, the exchange rate, the guide, and the sync’s own state. */
import { useContext, useState } from 'react';
import { dayDate } from '../../shared/time.js';
import Icon from '../../shared/Icon.jsx';
import { ago, mapsOpenIn, setMapsOpenIn } from './lib.js';
import { dollars } from './money.js';
import { TripConfigContext } from './tripConfig.js';
import { Chip, Fold } from './parts.jsx';

/**
 * Phone and watch alerts: the trip written into Google Calendar, kept in step
 * with Notion after every refresh. Off until asked for, and turning it off
 * takes back every event it put in — and only those.
 */
export function CalendarCard({ calendar, onChange }) {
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

/** Where directions open on this phone: the Google Maps app, Apple Maps, or the web. */
const MAPS_NAMES = { app: 'Google Maps app', apple: 'Apple Maps', web: 'in the browser' };

export function DirectionsCard() {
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
export function PesosCard({ fx }) {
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
export function GuideStatus({ guide }) {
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

export function Setup({ missing }) {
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

export function SyncBanner({ sync }) {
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
