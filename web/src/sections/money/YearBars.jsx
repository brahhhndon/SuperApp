import { useId } from 'react';
import { monthName, monthShort, usd } from './lib.js';

/* A shop's or a category's twelve months, one bar each, on one scale, the
   month in hand marked, an average as a dashed line when given. Read by
   pointer (a finger's reading stays, so the month's "See its purchases"
   can be tapped; a mouse clicks the month itself, roadmap N11), and each
   month in words for a screen reader. Shared by Spending's category sheet
   and the shop sheet (ShopSheet.jsx). */

const YW = 320;
const YH = 96;

/** Twelve months as bars on one scale, the usual month dashed across them;
    a pointer or finger on a month reads it. */
export default function YearBars({ history, average, month, at, onAt, label, onMonth }) {
  const titleId = useId();
  const tallest = Math.max(1, average || 0, ...history.map((h) => h.spent));
  const slot = YW / history.length;
  const y = (v) => YH - (v / tallest) * (YH - 4);
  const which = (event) => {
    const box = event.currentTarget.getBoundingClientRect();
    if (!box.width) return null;
    return Math.min(history.length - 1, Math.max(0, Math.floor(((event.clientX - box.left) / box.width) * history.length)));
  };
  const read = (event) => {
    const i = which(event);
    if (i != null) onAt(i);
  };
  return (
    <figure className="money-year">
      <svg viewBox={`0 0 ${YW} ${YH}`} preserveAspectRatio="none" role="img" aria-labelledby={titleId}
        className="money-year-svg" onPointerMove={read} onPointerDown={read}
        // A finger's reading stays, so "See its purchases" below can be
        // tapped; a mouse clicks the month itself (roadmap N11).
        onPointerLeave={(e) => { if (e.pointerType === 'mouse') onAt(null); }}
        onClick={(e) => {
          const i = which(e);
          if (onMonth && i != null && e.nativeEvent?.pointerType === 'mouse') onMonth(history[i].month);
        }}>
        <title id={titleId}>{label}</title>
        {history.map((h, i) => (
          <rect key={h.month} className={`money-year-bar${h.month === month ? ' is-this' : ''}${at === i ? ' is-at' : ''}`}
            x={i * slot + slot * 0.15} width={slot * 0.7} y={y(h.spent)} height={Math.max(0, YH - y(h.spent))} />
        ))}
        {average != null && <line className="money-pace-usual" x1="0" x2={YW} y1={y(average)} y2={y(average)} vectorEffect="non-scaling-stroke" />}
      </svg>
      <ol className="money-year-labels" aria-hidden="true">
        {history.map((h) => <li key={h.month} className={h.month === month ? 'is-this' : ''}>{monthShort(h.month)}</li>)}
      </ol>
      {/* The bars read by pointer only; each month in words, as Spending's
          twelve months are. */}
      <ul className="money-sr">
        {history.map((h) => <li key={h.month}>{monthName(h.month)}: {usd(h.spent, { whole: true })}</li>)}
      </ul>
    </figure>
  );
}
