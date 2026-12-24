import { useId, useState } from 'react';
import Fold from '../../shared/Fold.jsx';
import { dateWithYear, monthShort, moveWords, share, sharePct, shortDate, signedPct, usd } from './lib.js';
import { Term } from './terms.jsx';

/**
 * Investments, version 2 (roadmap X12): what the holdings add up to, from
 * GET /holdings/summary (apps/money/portfolio.py). Allocation by type, by
 * account and stocks against crypto (a stablecoin is cash); the day's
 * change; the portfolio against the S&P 500; realized and unrealized gains;
 * dividends and rewards by month. Copilot's and Monarch's Investments tabs
 * are the models; Kubera's "stablecoins are cash".
 *
 * Bars and lengths, one hue (net worth's blue, tokens.css "Money's
 * meanings"), and every bar has its words and dollars beside it, so nothing
 * is said by color. The two lines of the comparison differ by dash as well
 * as color and are named in a key and in the readout. Up and down are words
 * ("Up $240 (+3.5%)"), the green or coral only adds to them.
 *
 * Each part draws only when its answer is there: no Finnhub key means no
 * S&P 500 line, nothing kept means nothing drawn. Folds (Fold.jsx) keep the
 * sheet short on a phone and stay as you left them.
 */

const RANGES = [['1M', 30], ['3M', 91], ['YTD', 'ytd'], ['1Y', 365], ['All', null]];
const W = 320;
const H = 140;

function tone(n) {
  return n > 0.004 ? 'money-gain' : n < -0.004 ? 'money-loss' : '';
}

function Move({ change, pct, whole = true, className = '' }) {
  const words = moveWords(change, pct, { whole });
  if (!words) return null;
  return <span className={`${className} ${Math.abs(change) >= (whole ? 0.5 : 0.005) ? tone(change) : ''}`.trim()}>{words}</span>;
}

function quantityWords(q) {
  return Number(q || 0).toLocaleString('en-US', { maximumFractionDigits: 8 });
}

/** The day's change in one line: "Day change: Up $240 (+3.5%)". */
export function DayChange({ change }) {
  if (!change || change.change == null) return null;
  return (
    <p className="money-stat-note money-day-change">
      Day change: <Move change={change.change} pct={change.pct} />
    </p>
  );
}

/** Where the day's change came from, said once. */
function dayChangeSource(change) {
  const parts = [];
  if (change.quote_day) parts.push(`Stocks and funds: ${shortDate(change.quote_day)}’s close.`);
  if (change.reading_since) parts.push(`${change.quote_day ? 'The rest' : 'Each'}: since ${shortDate(change.reading_since)}’s reading.`);
  return parts.join(' ');
}

/** One list of shares: a name, its dollars and percent, and a bar as long as its share. */
function ShareRows({ rows, label }) {
  return (
    <ul className="money-alloc" aria-label={label}>
      {rows.map((r) => (
        <li key={r.id}>
          <span className="money-alloc-name">{r.label}</span>
          <span className="money-alloc-value">{usd(r.value, { whole: true })} · {sharePct(r.share)}</span>
          <span className="money-alloc-track" aria-hidden="true">
            <span style={{ width: `${Math.max(r.value > 0 ? 1 : 0, r.share * 100)}%` }} />
          </span>
        </li>
      ))}
    </ul>
  );
}

function splitWords(split) {
  return split.map((s) => `${s.label} ${sharePct(s.share)}`).join(' · ');
}

export function Allocation({ allocation }) {
  if (!allocation?.by_type?.length) return null;
  const accounts = (allocation.by_account || []).map((a) => ({
    ...a, label: a.institution && a.institution !== a.name ? `${a.name} · ${a.institution}` : a.name,
  }));
  return (
    <Fold id="money:inv-allocation" title="Allocation" level={3} titleClassName="money-h3"
      summary={splitWords(allocation.split || [])}>
      <p className="money-stat-note">
        {(allocation.split || []).map((s, i) => (
          <span key={s.id}>{i ? ' · ' : ''}{s.label} {usd(s.value, { whole: true })} ({sharePct(s.share)})</span>
        ))}
      </p>
      <h4 className="money-alloc-h">By type</h4>
      <ShareRows rows={allocation.by_type} label="By type" />
      {accounts.length > 1 && (
        <>
          <h4 className="money-alloc-h">By account</h4>
          <ShareRows rows={accounts} label="By account" />
        </>
      )}
      {allocation.largest && (
        <p className="money-dim money-small">
          Largest holding: {allocation.largest.ticker || allocation.largest.name}, {sharePct(allocation.largest.share)} of everything.
        </p>
      )}
      <p className="money-dim money-small">Stablecoins (USDC, USDT, DAI) count as cash.</p>
    </Fold>
  );
}

function sinceFor(range, last) {
  if (range == null) return null;
  const d = new Date(`${last}T12:00:00`);
  if (range === 'ytd') return `${last.slice(0, 4)}-01-01`;
  d.setDate(d.getDate() - range);
  return d.toISOString().slice(0, 10);
}

/** "+5.0%" from an index that started at 100. */
function fromHundred(v) {
  return signedPct(v / 100 - 1);
}

/** Ahead or behind, in percentage points. */
function againstWords(ours, theirs) {
  const gap = ours - theirs;
  const points = Math.abs(gap).toLocaleString('en-US', { maximumFractionDigits: 1 });
  if (Math.abs(gap) < 0.05) return 'Level with the S&P 500';
  return `${gap > 0 ? 'Ahead of' : 'Behind'} the S&P 500 by ${points} ${points === '1' ? 'point' : 'points'}`;
}

/**
 * The portfolio against SPY, both 100 at the range's first day. The
 * portfolio's line is the return of what was held, so money moved in or
 * out doesn't move it (portfolio.py).
 */
export function Benchmark({ benchmark }) {
  const titleId = useId();
  const [range, setRange] = useState(null);
  const [at, setAt] = useState(null);
  if (!benchmark) return null;
  const all = benchmark.points || [];
  const last = all.at(-1)?.day;
  const ranges = last ? RANGES.filter(([, n]) => n == null || (sinceFor(n, last) > all[0].day)) : [];
  const since = last ? sinceFor(range, last) : null;
  const picked = since ? all.filter((p) => p.day >= since) : all;
  const base = picked[0];
  const points = base ? picked.map((p) => ({ day: p.day, ours: (p.portfolio / base.portfolio) * 100,
    spy: (p.spy / base.spy) * 100 })) : [];
  const ready = benchmark.ready && points.length > 1;
  const values = points.flatMap((p) => [p.ours, p.spy]);
  const lo = Math.min(100, ...values);
  const hi = Math.max(100, ...values);
  const span = hi - lo || 1;
  const x = (i) => (points.length > 1 ? (i / (points.length - 1)) * W : W / 2);
  const y = (v) => 8 + (1 - (v - lo) / span) * (H - 16);
  const line = (key) => points.map((p, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(p[key]).toFixed(1)}`).join('');
  const read = (event) => {
    const box = event.currentTarget.getBoundingClientRect();
    if (!box.width || points.length < 2) return;
    setAt(Math.min(points.length - 1, Math.max(0, Math.round(((event.clientX - box.left) / box.width) * (points.length - 1)))));
  };
  const shown = at != null && points[at] ? points[at] : points.at(-1);
  return (
    <Fold id="money:inv-benchmark" title="Against the S&P 500" level={3} titleClassName="money-h3"
      summary={ready ? `${fromHundred(points.at(-1).ours)} against ${fromHundred(points.at(-1).spy)} since ${shortDate(points[0].day)}` : ''}>
      {!ready ? (
        <p className="money-dim">
          The S&P 500 line started {shortDate(benchmark.since)}, the first day its price was kept. It draws once there are a few days to compare.
        </p>
      ) : (
        <div className="money-stack-tight">
          <p className="money-stat-note">
            {shortDate(shown.day)}: you <span className={tone(shown.ours - 100)}>{fromHundred(shown.ours)}</span>,
            {' '}the S&P 500 {fromHundred(shown.spy)} since {shortDate(points[0].day)}. {againstWords(shown.ours, shown.spy)}.
          </p>
          {ranges.length > 1 && (
            <div className="money-chips" role="group" aria-label="How far back">
              {ranges.map(([name, n]) => (
                <button key={name} type="button" className="money-chip" aria-pressed={range === n}
                  onClick={() => { setRange(n); setAt(null); }}>{name}</button>
              ))}
            </div>
          )}
          <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" className="money-bench-svg" role="img"
            aria-labelledby={titleId} onPointerMove={read} onPointerDown={read}
            onPointerLeave={(e) => { if (e.pointerType === 'mouse') setAt(null); }}>
            <title id={titleId}>{`Your investments against the S&P 500 over ${points.length} days from ${shortDate(points[0].day)}: you ${fromHundred(points.at(-1).ours)}, the S&P 500 ${fromHundred(points.at(-1).spy)}`}</title>
            <line x1="0" x2={W} y1={y(100)} y2={y(100)} className="money-bench-base" vectorEffect="non-scaling-stroke" />
            <path d={line('spy')} className="money-bench-spy" vectorEffect="non-scaling-stroke" />
            <path d={line('ours')} className="money-bench-ours" vectorEffect="non-scaling-stroke" />
            {at != null && <line x1={x(at)} x2={x(at)} y1="0" y2={H} className="money-networth-at" vectorEffect="non-scaling-stroke" />}
          </svg>
          <ul className="money-legend">
            <li><span className="money-bench-key is-ours" aria-hidden="true" />You <strong>{fromHundred(shown.ours)}</strong></li>
            <li><span className="money-bench-key is-spy" aria-hidden="true" />S&P 500 (SPY) <strong>{fromHundred(shown.spy)}</strong></li>
          </ul>
          <p className="money-dim money-small">
            Both start at the same point on {shortDate(points[0].day)}. Yours is what your holdings did day to day, so money moved in or out doesn’t count as a gain; dividends aren’t in either line. The S&P 500 is kept from {shortDate(benchmark.since)}.
          </p>
        </div>
      )}
    </Fold>
  );
}

/** Every holding's move today, biggest first. */
export function Moves({ change }) {
  if (!change?.items?.length) return null;
  const top = change.items[0];
  const left = change.of - change.covered;
  return (
    <Fold id="money:inv-moves" title="Day change" count={change.items.length} level={3} titleClassName="money-h3"
      defaultOpen={false} summary={`Biggest: ${top.ticker || top.name} ${moveWords(top.change, top.pct)}`}>
      <p className="money-stat-note">In all: <Move change={change.change} pct={change.pct} /></p>
      <ul className="money-rows" aria-label="Day change by holding, biggest first">
        {change.items.map((m) => (
          <li key={`${m.account_id}-${m.security_id}`} className="money-row money-row-tight">
            <span className="money-row-main">
              <span className="money-row-name">{m.ticker || m.name}</span>
              <span className="money-row-sub">{usd(m.value, { whole: true })} now</span>
            </span>
            <span className="money-hold-figures"><Move change={m.change} pct={m.pct} className="money-row-sub" /></span>
          </li>
        ))}
      </ul>
      <p className="money-dim money-small money-inv-note">
        {dayChangeSource(change)}
        {left > 0 ? ` ${left} more ${left === 1 ? 'holding has' : 'holdings have'} no change yet: ${left === 1 ? 'it needs' : 'they need'} a second day’s reading.` : ''}
        {' '}Cash and stablecoins don’t move.
      </p>
    </Fold>
  );
}

function realizedWords(t) {
  if (!t || t.sales === 0) return 'No sales';
  if (t.gain == null) return 'Cost unknown';
  return moveWords(t.gain, null);
}

function RealizedRow({ label, t }) {
  return (
    <div>
      <dt><Term id="realized">{label}</Term></dt>
      <dd className="money-sum-stack">
        <span className={t?.gain != null ? tone(t.gain) : ''}>{realizedWords(t)}</span>
        {t?.unknown > 0 && (
          <span className="money-dim money-small money-block">
            {t.unknown} of {t.sales} {t.sales === 1 ? 'sale' : 'sales'} with no known cost ({usd(t.unknown_proceeds, { whole: true })} sold)
          </span>
        )}
        {t?.sheltered > 0 && (
          <span className="money-dim money-small money-block">
            {t.sheltered} of {t.sales} {t.sales === 1 ? 'sale' : 'sales'} in retirement or other tax-advantaged accounts
          </span>
        )}
      </dd>
    </div>
  );
}

export function Gains({ unrealized, realized }) {
  if (!unrealized && !realized) return null;
  const sales = realized?.sales || [];
  const year = realized?.year;
  const summary = [
    unrealized?.gain != null ? `Unrealized ${moveWords(unrealized.gain, null)}` : '',
    realized?.this_year?.sales ? `realized in ${year} ${realizedWords(realized.this_year)}` : '',
  ].filter(Boolean).join(', ');
  return (
    <Fold id="money:inv-gains" title="Gains" level={3} titleClassName="money-h3" defaultOpen={false} summary={summary}>
      <dl className="money-sum">
        <div>
          <dt><Term id="unrealized">Unrealized <span className="money-dim">· still held</span></Term></dt>
          <dd className="money-sum-stack">
            {unrealized?.gain != null ? <Move change={unrealized.gain} pct={unrealized.gain_pct} /> : 'Cost unknown'}
            {unrealized?.without_cost > 0 && (
              <span className="money-dim money-small money-block">leaving out {unrealized.without_cost} without a cost</span>
            )}
          </dd>
        </div>
        {realized && <RealizedRow label={`Realized in ${year}`} t={realized.this_year} />}
        {realized?.since && <RealizedRow label={`Realized since ${dateWithYear(realized.since)}`} t={realized.all} />}
      </dl>
      {sales.length > 0 && (
        <ul className="money-rows" aria-label="Sales, newest first">
          {sales.map((s) => (
            <li key={s.id} className="money-row money-row-tight">
              <span className="money-row-main">
                <span className="money-row-name">Sold {quantityWords(s.quantity)} {s.ticker || s.name}</span>
                <span className="money-row-sub">{dateWithYear(s.date)} · {s.account_name}</span>
              </span>
              <span className="money-hold-figures">
                <span className="money-row-amount">{s.proceeds != null ? usd(s.proceeds, { whole: true }) : ''}</span>
                {s.gain != null
                  ? <Move change={s.gain} pct={null} className="money-row-sub" />
                  : <span className="money-row-sub">Cost unknown</span>}
              </span>
            </li>
          ))}
        </ul>
      )}
      <p className="money-dim money-small money-inv-note">
        Realized is each sale less what those units cost: first in, first out from the activity kept, or the average cost on the reading before the sale. An estimate, not tax advice; the brokerage’s 1099-B is the record.
      </p>
    </Fold>
  );
}

export function Income({ income }) {
  const months = income?.months || [];
  if (!months.length) return null;
  const tallest = Math.max(...months.map((m) => m.total), 0);
  const newest = [...months].reverse();
  const parts = [`${usd(income.dividends)} in dividends`];
  if (income.rewards) parts.push(`${usd(income.rewards)} in Coinbase rewards`);
  return (
    <Fold id="money:inv-income" title="Dividends and rewards" level={3} titleClassName="money-h3" defaultOpen={false}
      summary={`${usd(income.total)} in the last 12 months`}>
      <p className="money-stat-note">{parts.join(' and ')}, the last 12 months.</p>
      {tallest > 0 ? (
        <ul className="money-alloc" aria-label="Dividends and rewards by month, newest first">
          {newest.map((m) => (
            <li key={m.month}>
              <span className="money-alloc-name">{monthShort(m.month)} {m.month.slice(0, 4)}</span>
              <span className="money-alloc-value">{m.total ? usd(m.total) : 'None'}</span>
              <span className="money-alloc-track" aria-hidden="true">
                <span style={{ width: `${m.total > 0 ? Math.max(1, share(m.total, tallest) * 100) : 0}%` }} />
              </span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="money-dim">No dividends or rewards in the last 12 months.</p>
      )}
      <p className="money-dim money-small money-inv-note">Coinbase rewards here are its one-off ones (Learn and earn, referrals). Staking rewards and USDC interest are in Staking and rewards, below, and not counted here.</p>
    </Fold>
  );
}

/** Everything above, in the order the sheet shows it. */
export default function PortfolioSummary({ summary }) {
  if (!summary?.allocation) return null;
  return (
    <>
      <Allocation allocation={summary.allocation} />
      <Benchmark benchmark={summary.benchmark} />
      <Moves change={summary.day_change} />
      <Gains unrealized={summary.unrealized} realized={summary.realized} />
      <Income income={summary.income} />
    </>
  );
}
