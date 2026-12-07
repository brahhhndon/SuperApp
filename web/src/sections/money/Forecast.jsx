import { useEffect, useId, useState } from 'react';
import { money } from '../../shared/api.js';
import Icon from '../../shared/Icon.jsx';
import Fold from '../../shared/Fold.jsx';
import { shortDate, usd } from './lib.js';

/**
 * Checking, day by day for 90 days (Simplifi's projected balance, the owner's
 * pick on 2026-11-05): the bills, paychecks and card payments on a rhythm,
 * and everyday spending from checking at its recent average, run forward
 * from today's balance (apps/money/insights.py `forecast`).
 *
 * One line, one scale. The cushion is a dashed rule, the lowest day a dot
 * with its amount, and a finger or pointer on the chart reads any day. Every
 * bill and paycheck behind the line is listed under it, which is also the
 * chart's table for a screen reader. A bank that hasn't answered lately is
 * said first: a stale balance makes every day after it wrong. The list starts
 * folded to its count and what comes in and goes out, and stays as you left
 * it (Fold.jsx, Nov 7).
 */

const W = 320;
const H = 112;
const PAD_Y = 10;

function scale(series, cushion) {
  const values = series.map((p) => p.balance);
  const lo = Math.min(...values, cushion, 0);
  const hi = Math.max(...values, cushion);
  const span = hi - lo || 1;
  const x = (i) => (series.length > 1 ? (i / (series.length - 1)) * W : W / 2);
  const y = (v) => PAD_Y + (1 - (v - lo) / span) * (H - PAD_Y * 2);
  return { x, y };
}

export function ForecastChart({ forecast }) {
  const { series, cushion, low } = forecast;
  const [at, setAt] = useState(null);
  const titleId = useId();
  if (!series?.length) return null;
  const { x, y } = scale(series, cushion);
  const line = series.map((p, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(p.balance).toFixed(1)}`).join('');
  const area = `${line}L${x(series.length - 1).toFixed(1)},${H}L0,${H}Z`;
  const lowIndex = series.findIndex((p) => p.date === low.date);
  const point = at != null ? series[at] : null;
  const events = point ? forecast.events.filter((e) => e.date === point.date) : [];

  const read = (event) => {
    const box = event.currentTarget.getBoundingClientRect();
    if (!box.width) return;
    const share = Math.min(1, Math.max(0, (event.clientX - box.left) / box.width));
    setAt(Math.round(share * (series.length - 1)));
  };

  return (
    <figure className="money-forecast">
      <div className="money-forecast-plot">
      <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" role="img" aria-labelledby={titleId}
        className="money-forecast-svg" onPointerMove={read} onPointerDown={read} onPointerLeave={() => setAt(null)}>
        <title id={titleId}>
          {`Checking from ${usd(forecast.start, { whole: true })} today to ${usd(forecast.end, { whole: true })} on ${shortDate(series.at(-1).date)}; lowest ${usd(low.balance, { whole: true })} on ${shortDate(low.date)}.`}
        </title>
        <path className="money-forecast-area" d={area} />
        <line className="money-forecast-cushion" x1="0" x2={W} y1={y(cushion)} y2={y(cushion)} />
        <path className="money-forecast-line" d={line} vectorEffect="non-scaling-stroke" />
        {point && (
          <line className="money-forecast-cross" x1={x(at)} x2={x(at)} y1="0" y2={H} vectorEffect="non-scaling-stroke" />
        )}
      </svg>
      {/* Dots in HTML over the chart, so they stay round however wide it is. */}
      {lowIndex >= 0 && (
        <span className="money-forecast-dot is-low" aria-hidden="true"
          style={{ left: `${(x(lowIndex) / W) * 100}%`, top: `${(y(low.balance) / H) * 100}%` }} />
      )}
      {point && (
        <span className="money-forecast-dot" aria-hidden="true"
          style={{ left: `${(x(at) / W) * 100}%`, top: `${(y(point.balance) / H) * 100}%` }} />
      )}
      </div>
      <figcaption className="money-forecast-read" aria-live="polite">
        {point ? (
          <>
            <strong>{shortDate(point.date)}: {usd(point.balance, { whole: true })}</strong>
            {events.length > 0 && <span> · {events.map((e) => `${e.name} ${e.amount > 0 ? '+' : '−'}${usd(e.amount, { whole: true })}`).join(', ')}</span>}
          </>
        ) : (
          <>
            <span className="money-forecast-key"><span className="money-forecast-swatch" aria-hidden="true" /> Checking</span>
            <span className="money-forecast-key"><span className="money-forecast-swatch is-cushion" aria-hidden="true" /> Cushion {usd(cushion, { whole: true })}</span>
          </>
        )}
      </figcaption>
    </figure>
  );
}

export default function Forecast() {
  const [data, setData] = useState(null);
  useEffect(() => {
    let live = true;
    money.get('/forecast').then((f) => { if (live) setData(f); })
      .catch(() => {});   // No forecast is no card: Overview's other cards stand on their own.
    return () => { live = false; };
  }, []);

  if (!data?.connected || !data.series?.length) return null;
  const last = data.series.at(-1);
  const coming = data.events.filter((e) => Math.abs(e.amount) >= 1);
  const sum = (list) => list.reduce((total, e) => total + Math.abs(e.amount), 0);
  const ins = coming.filter((e) => e.amount > 0);
  const outs = coming.filter((e) => e.amount < 0);
  const flows = [
    ins.length ? `${usd(sum(ins), { whole: true })} coming in` : '',
    outs.length ? `${usd(sum(outs), { whole: true })} going out` : '',
  ].filter(Boolean).join(', ');
  return (
    <section className="money-card" aria-labelledby="money-forecast">
      <div className="money-card-head">
        <h2 className="money-h2" id="money-forecast"><Icon name="clock" className="money-h2-icon" />Checking, next {data.days} days</h2>
        <span className="money-dim">{usd(last.balance, { whole: true })} on {shortDate(last.date)}</span>
      </div>
      {data.stale.length > 0 && (
        <p className="money-warn-text" role="status">
          {data.stale.join(' and ')} {data.stale.length === 1 ? 'hasn’t' : 'haven’t'} answered in two days, so this starts from an older balance.
        </p>
      )}
      <ForecastChart forecast={data} />
      <p className={data.below_cushion ? 'money-warn-text' : 'money-dim'}>
        Lowest {usd(data.low.balance, { whole: true })} on {shortDate(data.low.date)}
        {data.below_cushion ? `, below your cushion from ${shortDate(data.below_cushion.date)}` : ''}.
        {data.everyday_per_day > 0 ? ` Everyday spending from checking is counted at ${usd(data.everyday_per_day, { whole: true })} a day, its recent average.` : ''}
      </p>
      {coming.length > 0 && (
        <Fold id="money:overview-forecast-list" title="Every bill and paycheck in it" count={coming.length} level={3}
          summary={flows} defaultOpen={false} titleClassName="money-h3">
          <ul className="money-rows">
            {coming.map((e, i) => (
              <li key={`${e.date}-${e.name}-${i}`}>
                {/* Each opens Recurring, where it can be changed (roadmap N11). */}
                <a className="money-row money-row-open" href="#recurring">
                  <span className="money-row-main">
                    <span className="money-row-name">{e.name}</span>
                    <span className="money-row-sub">{shortDate(e.date)}{e.variable ? ' · varies' : ''}</span>
                  </span>
                  <span className={`money-row-amount${e.amount > 0 ? ' money-in' : ''}`}>
                    {e.amount > 0 ? '+' : ''}{usd(e.amount)}
                  </span>
                </a>
              </li>
            ))}
          </ul>
        </Fold>
      )}
    </section>
  );
}
