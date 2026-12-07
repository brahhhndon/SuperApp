import { useEffect, useState } from 'react';
import { Link } from 'react-router';
import { money } from '../../shared/api.js';
import Fold from '../../shared/Fold.jsx';
import { setFolded } from '../../shared/folds.js';
import { isPartner } from '../../shared/viewer.js';
import { EMPTY, toSearch } from './activityFilters.js';
import { daysBetween, inDays, serverToday, shortDate, usd } from './lib.js';

/**
 * What each trip cost (Copilot's trip tags, the owner's pick on 2026-11-05):
 * what was spent from its first day to its last, and the flights and hotels
 * bought in the six months before (apps/money/insights.py `trips`).
 *
 * Trips come from the Trip section as they're planned, and stay here after it
 * moves on; one can also be typed in. The charges are found by date, so a
 * trip's purchases open in Activity as that date range. The card folds to
 * its count and the latest trip, and stays as you left it (Fold.jsx, Nov 7).
 */
const FOLD = 'money:spending-trips';

export default function Trips() {
  const [items, setItems] = useState(null);
  const [form, setForm] = useState(null);
  const [error, setError] = useState('');

  // Bumped after a change, to read the list again.
  const [version, setVersion] = useState(0);
  useEffect(() => {
    let live = true;
    money.get('/trips').then((d) => { if (live) setItems(d?.items || []); })
      .catch((err) => { if (live) setError(err.message || 'Could not read trips.'); });
    return () => { live = false; };
  }, [version]);
  const load = () => setVersion((v) => v + 1);

  const add = async (event) => {
    event.preventDefault();
    try {
      await money.post('/trips', form);
      setForm(null);
      setError('');
      load();
    } catch (err) {
      setError(err.message || 'Could not add the trip.');
    }
  };

  // The form is in the card's body: open it if it was folded.
  const startAdding = () => {
    setFolded(FOLD, false);
    setForm({ name: '', start: '', end: '' });
  };

  const remove = async (trip) => {
    if (!globalThis.confirm?.(`Take ${trip.name} off this list? Its purchases stay.`)) return;
    try {
      await money.del(`/trips/${trip.id}`);
      load();
    } catch (err) {
      setError(err.message || 'Could not remove it.');
    }
  };

  if (!items) return null;
  const today = serverToday();
  // The latest by its first day, whatever order the list comes in.
  const latest = [...items].sort((a, b) => String(b.start).localeCompare(String(a.start)))[0];
  return (
    <Fold id={FOLD} title="Trips" count={items.length || null}
      summary={latest ? `Latest: ${latest.name}, ${usd(latest.total, { whole: true })}` : ''}
      className="money-card" titleClassName="money-h2" headingId="money-trips" region
      aside={!form && <button type="button" className="btn" onClick={startAdding}>Add a trip</button>}>
      {items.length === 0 && !form && (
        <p className="money-dim">A trip planned in the Trip section shows here with what it cost. Add an earlier one by its dates.{isPartner() ? ' The trips you add here are your own list.' : ''}</p>
      )}
      {form && (
        <form className="money-trip-form" onSubmit={add}>
          <label className="money-field">
            <span className="money-label">Name</span>
            <input className="money-input" value={form.name} maxLength={80} placeholder="Lisbon" autoComplete="off"
              onChange={(e) => setForm({ ...form, name: e.target.value })} />
          </label>
          <div className="money-field-pair">
            <label className="money-field">
              <span className="money-label">First day</span>
              <input type="date" className="money-input" value={form.start} required
                onChange={(e) => setForm({ ...form, start: e.target.value })} />
            </label>
            <label className="money-field">
              <span className="money-label">Last day</span>
              <input type="date" className="money-input" value={form.end} min={form.start || undefined} required
                onChange={(e) => setForm({ ...form, end: e.target.value })} />
            </label>
          </div>
          <div className="money-actions">
            <button type="submit" className="btn btn-primary">Add</button>
            <button type="button" className="btn" onClick={() => setForm(null)}>Cancel</button>
          </div>
        </form>
      )}
      {error && <p className="money-error" role="alert">{error}</p>}
      <ul className="money-rows">
        {items.map((t) => (
          <li className="money-row money-row-wrap" key={t.id}>
            <span className="money-row-main">
              <span className="money-row-name">{t.name}</span>
              <span className="money-row-sub">
                {shortDate(t.start)} to {shortDate(t.end)}
                {t.start > today ? ` · ${inDays(daysBetween(today, t.start))}` : ` · ${usd(t.per_day, { whole: true })} a day`}
                {t.abroad > 0 ? ` · ${usd(t.abroad, { whole: true })} abroad` : ''}
              </span>
              <span className="money-row-sub">
                {t.start > today ? 'Booked so far' : `${usd(t.during, { whole: true })} during`}
                {t.booked_ahead > 0 ? `${t.start > today ? ':' : ' ·'} ${usd(t.booked_ahead, { whole: true })} in ${t.booked_ahead_count} travel ${t.booked_ahead_count === 1 ? 'purchase' : 'purchases'}` : (t.start > today ? ': nothing yet' : '')}
              </span>
              {t.categories.length > 0 && (
                <span className="money-row-sub">{t.categories.slice(0, 3).map((c) => `${c.name} ${usd(c.total, { whole: true })}`).join(' · ')}</span>
              )}
              <span className="money-actions">
                <Link className="money-link"
                  to={{ search: toSearch({ ...EMPTY, from: t.start, to: t.end, show: 'spending' }), hash: '#activity' }}>
                  Purchases during it
                </Link>
                {t.source === 'you' && (
                  <button type="button" className="money-link" onClick={() => remove(t)}>Remove</button>
                )}
              </span>
            </span>
            <span className="money-row-amount">{usd(t.total, { whole: true })}</span>
          </li>
        ))}
      </ul>
    </Fold>
  );
}
