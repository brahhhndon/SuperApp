import { useEffect, useState } from 'react';
import { clientFor } from './api.js';
import { shortMoment } from './time.js';
import './vitals.css';
import Fold from './Fold.jsx';

/**
 * How fast the app is on the devices it is used on (docs/QUALITY.md).
 *
 * The 75th percentile of each measurement over the last week or month, for
 * the phone and the computer separately, against the budget: the same figure
 * Google's field data reports, from this app's own users (one). "That felt
 * slow" reports from the Display menu are listed under it, with where they
 * happened, because a number without the moment it describes is hard to act on.
 */

const api = clientFor('vitals');

const ABOUT = {
  'today-ready': ['Today ready', 'Today drawn with its data, from the moment the app opened'],
  LCP: ['Largest paint', 'When the main content appeared'],
  INP: ['Response to a tap', 'The slowest response to a tap or a key, roughly'],
  CLS: ['Layout shift', 'How much the page jumped as it loaded'],
  FCP: ['First paint', 'When anything at all appeared'],
  TTFB: ['Server reply', 'When the first byte arrived'],
};
const ORDER = ['today-ready', 'LCP', 'INP', 'CLS', 'FCP', 'TTFB'];
const DEVICES = [['phone', 'iPhone'], ['computer', 'Computer']];

function format(name, value, unit) {
  if (value === null || value === undefined) return '—';
  if (name === 'CLS') return value.toFixed(3);
  return value >= 1000 ? `${(value / 1000).toFixed(2)} s` : `${Math.round(value)} ${unit || 'ms'}`;
}

/** Word, color and position: never color alone. */
function Verdict({ metric }) {
  if (!metric) return null;
  const [word, tone] = metric.on_target ? ['On target', 'good'] : metric.within ? ['Within budget', 'ok'] : ['Over budget', 'bad'];
  return <span className={`vitals-pill is-${tone}`}>{word}</span>;
}

export default function Vitals() {
  const [days, setDays] = useState(7);
  const [data, setData] = useState(null);
  const [error, setError] = useState('');

  useEffect(() => {
    let live = true;
    api.get('', { params: { days } })
      .then((d) => { if (live) { setData(d); setError(''); } })
      .catch((e) => { if (live) setError(e.message || 'Could not reach the server.'); });
    return () => { live = false; };
  }, [days]);

  return <VitalsView data={data} error={error} days={days} onDays={setDays} />;
}

/** The page itself, from data alone: what /__states renders in each state. */
export function VitalsView({ data, error = '', days = 7, onDays = () => {} }) {
  const setDays = onDays;
  const find = (name, device, route = 'all') =>
    data?.metrics.find((m) => m.name === name && m.device === device && m.route === route);
  const routes = data ? [...new Set(data.metrics.filter((m) => m.route !== 'all').map((m) => m.route))].sort() : [];
  const empty = data && data.metrics.length === 0;

  return (
    <div className="vitals">
      <h1>Speed on your devices</h1>
      <p className="vitals-sub">
        The 75th percentile of what this app measured on your phone and your computer: three in
        four visits were at least this fast.
      </p>
      <div className="vitals-range" role="radiogroup" aria-label="Period">
        {[[7, 'Last 7 days'], [30, 'Last 30 days']].map(([n, label]) => (
          <button key={n} type="button" role="radio" aria-checked={days === n}
            className={`vitals-range-option${days === n ? ' is-on' : ''}`} onClick={() => setDays(n)}>
            {label}
          </button>
        ))}
      </div>

      {error && <p className="vitals-error" role="alert">{error}</p>}
      {!data && !error && <p className="vitals-sub" aria-busy="true">Reading the measurements…</p>}
      {empty && (
        <p className="vitals-empty">
          Nothing measured yet. Measurements arrive from the deployed app as you use it, phone
          and computer alike, and are kept for six months.
        </p>
      )}

      {data && !empty && (
        <>
          <table className="vitals-table">
            <thead>
              <tr>
                <th scope="col">Measure</th>
                {DEVICES.map(([id, label]) => <th key={id} scope="col">{label}</th>)}
                <th scope="col">Budget</th>
              </tr>
            </thead>
            <tbody>
              {ORDER.map((name) => {
                const budget = data.budgets[name];
                return (
                  <tr key={name}>
                    <th scope="row">
                      <span className="vitals-name">{ABOUT[name][0]}</span>
                      <span className="vitals-about">{ABOUT[name][1]}</span>
                    </th>
                    {DEVICES.map(([id, label]) => {
                      const m = find(name, id);
                      return (
                        <td key={id}>
                          <span className="vitals-device" aria-hidden="true">{label}</span>
                          <span className="vitals-value">{m ? format(name, m.p75, budget.unit) : '—'}</span>
                          {m && <span className="vitals-count">{m.count} {m.count === 1 ? 'visit' : 'visits'}</span>}
                          <Verdict metric={m} />
                        </td>
                      );
                    })}
                    <td className="vitals-budget">
                      {format(name, budget.target, budget.unit)} target · {format(name, budget.good, budget.unit)} limit
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>

          {routes.length > 0 && (
            <Fold id="vitals:routes" className="vitals-routes" title="Largest paint, screen by screen">
              <ul>
                {routes.map((route) => (
                  <li key={route}>
                    <span className="vitals-route">{route}</span>
                    {DEVICES.map(([id, label]) => {
                      const m = find('LCP', id, route);
                      return m ? (
                        <span key={id} className="vitals-route-figure">
                          {label} {format('LCP', m.p75)} <Verdict metric={m} />
                        </span>
                      ) : null;
                    })}
                  </li>
                ))}
              </ul>
            </Fold>
          )}
        </>
      )}

      {data && (
        <Fold id="vitals:felt-slow" className="vitals-friction" title="Felt slow">
          {data.friction.length === 0 ? (
            <p className="vitals-sub">
              Nothing flagged. When something drags, tap “That felt slow” in the Display menu and it
              lands here with the screen it happened on.
            </p>
          ) : (
            <ul>
              {data.friction.map((f) => (
                <li key={`${f.at}-${f.route}`}>
                  <time dateTime={f.at}>{shortMoment(f.at)}</time>
                  <span className="vitals-route">{f.route}</span>
                  <span>{f.device === 'phone' ? 'iPhone' : f.device === 'computer' ? 'Computer' : 'Other'}</span>
                  {f.detail && <span className="vitals-about">{f.detail}</span>}
                </li>
              ))}
            </ul>
          )}
        </Fold>
      )}
    </div>
  );
}
