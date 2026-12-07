import { useEffect, useState } from 'react';
import { clientFor } from './api.js';
import { shortMoment } from './time.js';
import './vitals.css';
import Fold from './Fold.jsx';

/**
 * Every model call, written down (docs/specs/ai.md: "a small Datasette-style
 * browser or a /ai-log screen"). A week per feature, then the last calls:
 * which model answered, how long it took, what it cost, how it ended. Dollars
 * per day sit above, against the daily cap (AI_DAILY_DOLLAR_CAP, core/budget.py;
 * prices in core/pricing.py). What was asked and
 * answered stays on the server. Not linked from the frame, like /vitals; the
 * palette and Schedules reach it.
 */
const api = clientFor('ai-log');

const NAMES = { capture: 'Add (filing)', gist: 'The short version', menu: 'Menu reader', career: 'Career writing' };

function seconds(ms) {
  if (ms == null) return '';
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`;
}

const when = shortMoment;

/** "1.2k in · 340 out", or a dash when the provider reported nothing. */
export function tokens(tokensIn, tokensOut) {
  if (!tokensIn && !tokensOut) return '—';
  const n = (v) => (v >= 10000 ? `${Math.round(v / 1000)}k` : v >= 1000 ? `${(v / 1000).toFixed(1)}k` : String(v || 0));
  return `${n(tokensIn)} in · ${n(tokensOut)} out`;
}

/** "$1.24", "$0.0031" below a cent, "$0" for a free call, a dash when unknown. */
export function dollars(v) {
  if (v == null) return '—';
  if (v === 0) return '$0';
  if (v < 0.0001) return '<$0.0001';
  return v < 0.01 ? `$${v.toFixed(4)}` : `$${v.toFixed(2)}`;
}

function dayName(day) {
  const [y, m, d] = day.split('-').map(Number);
  return new Date(y, m - 1, d).toLocaleDateString('en-US', { weekday: 'short', month: 'short', day: 'numeric' });
}

export function AiLogView({ calls, summary, days = [], cap = null }) {
  const limit = cap && cap.daily_usd;
  return (
    <>
      {days.length > 0 && (
        <Fold region id="ai-log:dollars" title="Dollars by day" headingId="ai-dollars">
          <p className="vitals-sub">
            {limit != null
              ? `Today ${dollars(cap.spent_today_usd)} of the ${dollars(limit)} daily cap. Past it, paid calls are refused until midnight.`
              : `Today ${dollars(cap ? cap.spent_today_usd : days[0].cost_usd)}. The daily cap is off.`}
          </p>
          <div className="ai-log-scroll" data-scroll-hint>
            <table className="vitals-table">
              <thead><tr><th>Day</th><th>Calls</th><th>Paid</th><th>Cost</th></tr></thead>
              <tbody>
                {days.map((d) => (
                  <tr key={d.day}>
                    <td>{dayName(d.day)}</td><td data-label="Calls">{d.calls}</td>
                    <td data-label="Paid">{d.paid_calls}</td><td data-label="Cost">{dollars(d.cost_usd)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Fold>
      )}
      <Fold region id="ai-log:week" title="This week" headingId="ai-week">
        {summary.length === 0 ? <p className="vitals-empty">No model calls this week.</p> : (
          <div className="ai-log-scroll" data-scroll-hint>
            <table className="vitals-table">
              <thead><tr><th>Feature</th><th>Calls</th><th>Failed</th><th>Typical time</th><th>Tokens</th><th>Cost</th><th>Last</th></tr></thead>
              <tbody>
                {summary.map((s) => (
                  <tr key={s.feature}>
                    <td>{NAMES[s.feature] || s.feature}</td><td data-label="Calls">{s.calls}</td>
                    <td data-label="Failed">{s.failed}</td><td data-label="Typical time">{seconds(s.typical_ms)}</td>
                    <td data-label="Tokens">{tokens(s.tokens_in, s.tokens_out)}</td>
                    <td data-label="Cost">{dollars(s.cost_usd)}</td>
                    <td data-label="Last">{when(s.last)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Fold>
      <Fold region id="ai-log:recent" title="Last calls" headingId="ai-recent">
        {calls.length === 0 ? <p className="vitals-empty">Nothing yet.</p> : (
          <div className="ai-log-scroll" data-scroll-hint>
            <table className="vitals-table">
              <thead><tr><th>When</th><th>Feature</th><th>Model</th><th>Time</th><th>Tokens</th><th>Cost</th><th>Outcome</th></tr></thead>
              <tbody>
                {calls.map((c, i) => (
                  <tr key={`${c.at}-${i}`}>
                    <td>{when(c.at)}</td><td data-label="Feature">{NAMES[c.feature] || c.feature}</td>
                    <td data-label="Model">{c.model}</td><td data-label="Time">{seconds(c.latency_ms)}</td>
                    <td data-label="Tokens">{tokens(c.tokens_in, c.tokens_out)}</td>
                    <td data-label="Cost">{dollars(c.cost_usd)}</td>
                    <td data-label="Outcome">{c.outcome === 'ok' ? 'Answered' : c.outcome === 'refused' ? 'Refused (daily cap)' : c.outcome}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Fold>
    </>
  );
}

export default function AiLog() {
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  useEffect(() => {
    api.get('').then(setData).catch((err) => setError(err.message || 'The log could not be read.'));
  }, []);
  return (
    <div className="vitals">
      <h1>AI log</h1>
      <p className="vitals-sub">Every call to a model: which one answered, how long it took, what it used and cost, how it ended.</p>
      {error && <p className="vitals-error" role="alert">{error}</p>}
      {!data && !error && <p className="vitals-empty">Reading…</p>}
      {data && <AiLogView calls={data.calls || []} summary={data.summary || []} days={data.days || []} cap={data.cap || null} />}
    </div>
  );
}
