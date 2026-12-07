import { useEffect, useId, useState } from 'react';
import { Link } from 'react-router';
import { monthLink } from './activityFilters.js';
import { money } from '../../shared/api.js';
import { monthName, monthShort, share, usd } from './lib.js';

/**
 * Cash flow (Monarch's Sankey and Copilot's Cash Flow, the owner's pick on
 * 2026-11-05): money in, money out, what was kept and the share of income
 * that was, for the month on screen, then twelve months of in beside out.
 *
 * Out is spending and bills less refunds; card payments, transfers and
 * saving move money between your own accounts and are neither
 * (apps/money/insights.py `cashflow`). Two bars a month on one scale, in the
 * accent and a quiet tone with a key; a tap or pointer on a month reads it.
 *
 * Above the bars, money out added up day by day against the same days of
 * the month before (gameplan item 11): this month solid, last month dotted,
 * named in words in the key and in the sentence under it, so it reads
 * without color. A finger or pointer on it reads both on any day.
 */
export default function CashFlow({ month }) {
  const [data, setData] = useState(null);
  const [at, setAt] = useState(null);
  useEffect(() => {
    let live = true;
    money.get('/cashflow', { params: { month } }).then((d) => { if (live) setData(d); }).catch(() => {});
    return () => { live = false; };
  }, [month]);
  if (!data?.history) return null;
  if (!data.income && !data.out && !data.history.some((h) => h.income || h.out)) return null;

  const tallest = Math.max(1, ...data.history.map((h) => Math.max(h.income, h.out)));
  const read = at != null ? data.history[at] : null;
  return (
    <section className="money-card" aria-labelledby="money-flow">
      <div className="money-card-head">
        <h2 className="money-h2" id="money-flow">Cash flow</h2>
        {data.rate_12 != null && <span className="money-dim">Kept {Math.round(data.rate_12 * 100)}% over 12 months</span>}
      </div>
      <dl className="money-review-numbers">
        <div><dt>Came in</dt><dd className="money-in">{usd(data.income, { whole: true })}</dd></div>
        <div><dt>Went out</dt><dd>{usd(data.out, { whole: true })}</dd></div>
        <div>
          <dt>{data.current ? 'Kept so far' : 'Kept'}</dt>
          <dd>{data.kept < 0 ? '−' : ''}{usd(data.kept, { whole: true })}{data.rate != null ? ` · ${Math.round(data.rate * 100)}%` : ''}</dd>
        </div>
      </dl>
      <LastPeriod month={month} prior={data.prior} daily={data.daily} current={data.current} />
      {/* Only for a month that's over: early in one, rent lands before the paycheck. */}
      {data.kept < 0 && !data.current && <p className="money-warn-text">More went out than came in.</p>}
      {/* A mouse leaving clears the reading; a tapped month stays, so its
          "See … purchases" can be reached (roadmap N11). */}
      <ol className="money-flow" aria-label="Money in and out, the last twelve months"
        onPointerLeave={(e) => { if (e.pointerType === 'mouse') setAt(null); }}>
        {data.history.map((h, i) => (
          <li key={h.month} className={h.month === month ? 'is-this' : ''}>
            <button type="button" className="money-flow-month" aria-pressed={at === i}
              onPointerEnter={() => setAt(i)} onFocus={() => setAt(i)} onClick={() => setAt(at === i ? null : i)}
              aria-label={`${monthName(h.month)}: ${usd(h.income, { whole: true })} in, ${usd(h.out, { whole: true })} out`}>
              <span className="money-flow-bars" aria-hidden="true">
                <span className="money-flow-in" style={{ height: `${Math.max(h.income ? 3 : 0, share(h.income, tallest) * 100)}%` }} />
                <span className="money-flow-out" style={{ height: `${Math.max(h.out ? 3 : 0, share(h.out, tallest) * 100)}%` }} />
              </span>
              <span className="money-history-label" aria-hidden="true">{monthShort(h.month)}</span>
            </button>
          </li>
        ))}
      </ol>
      <p className="money-forecast-read" aria-live="polite">
        {read ? (
          <>
          <strong>
            {monthName(read.month)}: {usd(read.income, { whole: true })} in, {usd(read.out, { whole: true })} out,
            {' '}{read.kept < 0 ? '−' : ''}{usd(read.kept, { whole: true })} kept
            {/* The month's savings rate (roadmap N17). */}
            {read.income > 0 ? ` (${Math.round((read.kept / read.income) * 100)}%)` : ''}
          </strong>
          {' '}
          <Link className="money-link" to={{ search: monthLink(read.month), hash: '#activity' }}>
            See {monthShort(read.month)}’s purchases
          </Link>
          </>
        ) : (
          <>
            <span className="money-forecast-key"><span className="money-flow-swatch is-in" aria-hidden="true" /> In</span>
            <span className="money-forecast-key"><span className="money-flow-swatch is-out" aria-hidden="true" /> Out</span>
          </>
        )}
      </p>
      {data.moved_to_saving > 0 && (
        <p className="money-dim">{usd(data.moved_to_saving, { whole: true })} moved to saving this month, counted as kept.</p>
      )}
    </section>
  );
}

const W = 320;
const H = 96;
const PAD = 8;

/** "Nov 7" for day 7 of "2026-11". */
const dayOf = (month, day) => `${monthShort(month)} ${day}`;

export function LastPeriod({ month, prior, daily, current }) {
  const [at, setAt] = useState(null);
  const titleId = useId();
  const mine = daily?.this || [];
  const last = daily?.last || [];
  if (!prior || !mine.length || !last.length) return null;
  const days = Math.max(daily.days || 0, mine.length, last.length);
  const top = Math.max(1, ...mine, ...last);
  // Refunds can take a running total below zero: the scale reaches it.
  const bottom = Math.min(0, ...mine, ...last);
  const x = (day) => ((day - 1) / Math.max(1, days - 1)) * W;
  const y = (v) => PAD + (1 - (v - bottom) / (top - bottom)) * (H - PAD * 2);
  const path = (values) => values.map((v, i) => `${i ? 'L' : 'M'}${x(i + 1).toFixed(1)},${y(v).toFixed(1)}`).join('');
  const zero = y(0).toFixed(1);
  const line = path(mine);
  const area = `${line}L${x(mine.length).toFixed(1)},${zero}L0,${zero}Z`;
  const end = mine.length;
  const now = mine[end - 1];
  const then = last[Math.min(end, last.length) - 1];
  const word = current ? 'this month' : monthShort(month);
  const lastDay = dayOf(prior.month, Math.min(end, last.length));
  const sentence = current
    ? `By ${dayOf(month, end)}, ${usd(now, { whole: true })} out; last month by ${lastDay}, ${usd(then, { whole: true })}.`
    : `${usd(now, { whole: true })} out in ${monthShort(month)}; ${usd(last.at(-1), { whole: true })} in ${monthShort(prior.month)}.`;

  const read = (event) => {
    const box = event.currentTarget.getBoundingClientRect();
    if (!box.width) return;
    const share = Math.min(1, Math.max(0, (event.clientX - box.left) / box.width));
    setAt(1 + Math.round(share * (days - 1)));
  };
  const reading = at != null ? {
    day: at,
    mine: at <= mine.length ? mine[at - 1] : null,
    last: at <= last.length ? last[at - 1] : null,
  } : null;

  return (
    <figure className="money-pace money-flow-last">
      <div className="money-forecast-plot">
        <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" role="img" aria-labelledby={titleId}
          className="money-pace-svg" onPointerMove={read} onPointerDown={read} onPointerLeave={() => setAt(null)}>
          <title id={titleId}>{`Money out day by day, ${word} against ${monthShort(prior.month)}. ${sentence}`}</title>
          <line className="money-pace-base" x1="0" x2={W} y1={zero} y2={zero} vectorEffect="non-scaling-stroke" />
          <path className="money-flow-last-line" d={path(last)} vectorEffect="non-scaling-stroke" />
          <path className="money-forecast-area" d={area} />
          <path className="money-forecast-line" d={line} vectorEffect="non-scaling-stroke" />
          {reading && (
            <line className="money-forecast-cross" x1={x(reading.day)} x2={x(reading.day)} y1="0" y2={H}
              vectorEffect="non-scaling-stroke" />
          )}
        </svg>
        <span className="money-forecast-dot is-low" aria-hidden="true"
          style={{ left: `${(x(end) / W) * 100}%`, top: `${(y(now) / H) * 100}%` }} />
      </div>
      <figcaption className="money-forecast-read" aria-live="polite">
        {reading ? (
          <strong>
            {reading.mine != null ? `${dayOf(month, reading.day)}: ${usd(reading.mine, { whole: true })} out` : ''}
            {reading.mine != null && reading.last != null ? ' · ' : ''}
            {reading.last != null ? `${dayOf(prior.month, reading.day)}: ${usd(reading.last, { whole: true })}` : ''}
          </strong>
        ) : (
          <>
            <span className="money-forecast-key">
              <span className="money-forecast-swatch" aria-hidden="true" /> {current ? 'This month' : monthShort(month)}
            </span>
            <span className="money-forecast-key">
              <span className="money-forecast-swatch is-last" aria-hidden="true" /> {current ? 'Last month' : monthShort(prior.month)}
            </span>
          </>
        )}
      </figcaption>
      <p className="money-dim money-flow-last-said">{sentence}</p>
    </figure>
  );
}
