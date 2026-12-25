import { useEffect, useId, useState } from 'react';
import { money } from '../../shared/api.js';
import Sheet from '../../shared/Sheet.jsx';
import { labelOf, otherOwner, shortDate, usd, viewerOwner } from './lib.js';
import Pending from '../../shared/Pending.jsx';
import Problem from './Problem.jsx';

/**
 * Net worth over time (roadmap N16, Nov 7; the gameplan's item 13): every day
 * the server has (GET /net-worth/days, each account's last reading carried over a
 * day it wasn't read), over a range you choose, for everything or by whose it
 * is, as a line a finger or pointer reads day by day; and that day's cash,
 * investments and debts. Kubera's daily snapshots and Monarch's owner filter
 * are the models.
 */

const RANGES = [['1M', 30], ['3M', 90], ['6M', 182], ['1Y', 365], ['All', null]];
// Read when drawn, so the partner's chip carries her name as set.
const whoseChoices = () => [['total', 'In all'], [viewerOwner(), 'Mine'], [otherOwner(), labelOf(otherOwner())], ['both', 'Joint']];
const W = 320;
const H = 120;

export default function NetWorthSheet({ open, onClose }) {
  const titleId = useId();
  const [answer, setAnswer] = useState({ data: null, error: '' });
  const [range, setRange] = useState(90);
  const [whose, setWhose] = useState('total');
  const [at, setAt] = useState(null);
  useEffect(() => {
    if (!open) return undefined;
    let live = true;
    money.get('/net-worth/days').then((d) => { if (live) setAnswer({ data: d, error: '' }); })
      .catch((err) => { if (live) setAnswer({ data: null, error: err.message || 'Could not read net worth.' }); });
    return () => { live = false; };
  }, [open]);
  const all = answer.data?.days || [];
  const last = all.at(-1);
  const since = range && last ? (() => {
    const d = new Date(`${last.day}T12:00:00`);
    d.setDate(d.getDate() - range);
    return d.toISOString().slice(0, 10);
  })() : null;
  const days = since ? all.filter((d) => d.day >= since) : all;
  // Only the owners that hold something get a chip.
  const owners = whoseChoices().filter(([id]) => id === 'total' || all.some((d) => Math.abs(d[id] || 0) >= 1));
  const values = days.map((d) => d[whose] ?? 0);
  const lo = Math.min(...values);
  const hi = Math.max(...values);
  const span = hi - lo || 1;
  const x = (i) => (values.length > 1 ? (i / (values.length - 1)) * W : W / 2);
  const y = (v) => 6 + (1 - (v - lo) / span) * (H - 12);
  const path = values.map((v, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join('');
  const read = (event) => {
    const box = event.currentTarget.getBoundingClientRect();
    if (!box.width || values.length < 2) return;
    setAt(Math.min(values.length - 1, Math.max(0, Math.round(((event.clientX - box.left) / box.width) * (values.length - 1)))));
  };
  const shown = at != null && days[at] ? days[at] : last && days.at(-1);
  const first = days[0];
  // Less what accounts linked since the first day brought in: linking one is not a rise.
  const later = shown ? days.slice(1, days.indexOf(shown) + 1) : [];
  const change = first && shown
    ? (shown[whose] ?? 0) - (first[whose] ?? 0) - later.reduce((sum, d) => sum + (d.new?.[whose] || 0), 0) : null;
  const added = later.some((d) => Math.abs(d.new?.[whose] || 0) >= 1);
  const label = owners.find(([id]) => id === whose)?.[1] || 'In all';
  return (
    <Sheet open={open} onClose={() => { setAt(null); onClose(); }} title="Net worth" titleId="money-networth-sheet" scope="section-money">
      {answer.error && <Problem error={answer.error} />}
      {!answer.data && !answer.error && <Pending label="Reading net worth" />}
      {answer.data && (all.length === 0 ? (
        <p className="money-dim">Net worth draws once the daily readings start.</p>
      ) : (
        <div className="money-stack">
          <div className="money-stat">
            <p className="money-big-2">{usd(shown[whose] ?? 0, { whole: true })}</p>
            <p className="money-stat-note">
              {label} · {shortDate(shown.day)}
              {change != null && Math.abs(change) >= 1 && shown !== first
                ? ` · ${change >= 0 ? 'up' : 'down'} ${usd(Math.abs(change), { whole: true })} since ${shortDate(first.day)}${added ? ', not counting accounts added' : ''}` : ''}
            </p>
          </div>
          <div className="money-chips" role="group" aria-label="How far back">
            {RANGES.map(([name, n]) => (
              <button key={name} type="button" className="money-chip" aria-pressed={range === n}
                onClick={() => { setRange(n); setAt(null); }}>{name}</button>
            ))}
          </div>
          {owners.length > 1 && (
            <div className="money-chips" role="group" aria-label="Whose">
              {owners.map(([id, name]) => (
                <button key={id} type="button" className="money-chip" aria-pressed={whose === id}
                  onClick={() => { setWhose(id); setAt(null); }}>{name}</button>
              ))}
            </div>
          )}
          {values.length > 1 && (
            <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" className="money-networth-svg" role="img"
              aria-labelledby={titleId} onPointerMove={read} onPointerDown={read}
              onPointerLeave={(e) => { if (e.pointerType === 'mouse') setAt(null); }}>
              <title id={titleId}>{`${label} net worth, ${days.length} days from ${shortDate(first.day)}: ${usd(values[0], { whole: true })} then, ${usd(values.at(-1), { whole: true })} at the end`}</title>
              <path d={path} className="money-networth-line" vectorEffect="non-scaling-stroke" />
              {at != null && <line x1={x(at)} x2={x(at)} y1="0" y2={H} className="money-networth-at" vectorEffect="non-scaling-stroke" />}
            </svg>
          )}
          {whose === 'total' && (
            <dl className="money-sum">
              <div><dt>Cash</dt><dd>{usd(shown.cash, { whole: true })}</dd></div>
              <div><dt>Investments</dt><dd>{usd(shown.invested, { whole: true })}</dd></div>
              <div><dt>Owed</dt><dd>−{usd(shown.owed, { whole: true })}</dd></div>
            </dl>
          )}
          <p className="money-dim money-small">One reading a day; a day an account wasn’t read keeps its last balance.</p>
        </div>
      ))}
    </Sheet>
  );
}
