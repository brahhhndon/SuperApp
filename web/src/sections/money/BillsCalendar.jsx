import { useEffect, useId, useState } from 'react';
import { money } from '../../shared/api.js';
import Fold from '../../shared/Fold.jsx';
import { monthName, shortDate, usd } from './lib.js';

/**
 * The bills calendar (roadmap N18, Nov 7; Monarch's recurring calendar): a
 * month of what recurs, each bill, subscription, paycheck and card due on its
 * day, with what happened to it (GET /recurring/calendar): paid, a different
 * amount, waiting (its day has passed, still within its window), late, due
 * today or upcoming. A day's dots say how many; a tap lists them, each in
 * words, never color alone.
 */

const WEEKDAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
const STATE_WORDS = {
  paid: 'Paid', different: 'Paid a different amount', waiting: 'Not seen yet', late: 'Late', due: 'Due today',
  upcoming: 'Coming',
};
const KIND_WORDS = { income: 'Coming in', bill: 'Bill', subscription: 'Subscription', card: 'Card due' };
// What a day's mark says: the most pressing state on it.
const RANK = ['late', 'due', 'waiting', 'different', 'upcoming', 'paid'];

const shift = (month, by) => {
  const [y, m] = month.split('-').map(Number);
  const d = new Date(y, m - 1 + by, 1);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`;
};

export default function BillsCalendar({ today }) {
  const headingId = useId();
  const thisMonth = today.slice(0, 7);
  const [month, setMonth] = useState(thisMonth);
  const [answer, setAnswer] = useState({ month: null, data: null });
  const [picked, setPicked] = useState(null);
  useEffect(() => {
    let live = true;
    money.get('/recurring/calendar', { params: { month } })
      .then((d) => { if (live) setAnswer({ month, data: d }); })
      .catch(() => { if (live) setAnswer({ month, data: null }); });
    return () => { live = false; };
  }, [month]);
  const data = answer.month === month ? answer.data : null;
  if (answer.month === month && !data?.items?.length && month === thisMonth) return null;
  const items = data?.items || [];
  const byDay = {};
  for (const it of items) (byDay[it.date] ||= []).push(it);
  const lead = data ? (data.first_weekday + 1) % 7 : 0;
  const days = data ? Array.from({ length: data.length }, (_, i) => `${month}-${String(i + 1).padStart(2, '0')}`) : [];
  const cells = [...Array(lead).fill(null), ...days];
  const late = items.filter((i) => i.state === 'late').length;
  const left = items.filter((i) => ['upcoming', 'due', 'waiting'].includes(i.state) && i.kind !== 'income')
    .reduce((sum, i) => sum + i.expected, 0);
  const shown = picked && byDay[picked] ? byDay[picked] : null;
  const go = (by) => { setMonth(shift(month, by)); setPicked(null); };
  return (
    <Fold id="money:recurring-calendar" title="Calendar" count={late || null}
      summary={late ? `${late} late` : left > 0 ? `${usd(left, { whole: true })} still to go out in ${monthName(month)}` : monthName(month)}
      className="money-card" titleClassName="money-h2" headingId={headingId} region>
      <div className="money-card-head">
        <button type="button" className="btn money-quiet" onClick={() => go(-1)} aria-label="The month before">‹</button>
        <span className="money-h3">{monthName(month)}</span>
        <button type="button" className="btn money-quiet" onClick={() => go(1)} aria-label="The month after">›</button>
      </div>
      {data && (
        <>
          <div className="money-cal" role="group" aria-label={`What recurs in ${monthName(month)}`}>
            <div className="money-cal-row" aria-hidden="true">
              {WEEKDAYS.map((w) => <span key={w} className="money-cal-weekday">{w}</span>)}
            </div>
            {Array.from({ length: Math.ceil(cells.length / 7) }, (_, r) => (
              <div className="money-cal-row" key={r}>
                {cells.slice(r * 7, r * 7 + 7).map((d, i) => {
                  if (!d) return <span key={`blank-${i}`} aria-hidden="true" />;
                  const here = byDay[d] || [];
                  const worst = RANK.find((s) => here.some((x) => x.state === s));
                  return (
                    <button key={d} type="button" aria-pressed={picked === d}
                      className={`money-cal-day money-bills-day${worst ? ` is-${worst}` : ''}${d === today ? ' is-today' : ''}`}
                      aria-label={`${shortDate(d)}: ${here.length ? here.map((x) => `${x.name} ${STATE_WORDS[x.state].toLowerCase()}`).join(', ') : 'nothing'}`}
                      onClick={() => setPicked(picked === d ? null : d)}>
                      <span className="money-cal-date">{Number(d.slice(8))}</span>
                      {here.length > 0 && <span className="money-bills-dots" aria-hidden="true">{'•'.repeat(Math.min(3, here.length))}</span>}
                    </button>
                  );
                })}
              </div>
            ))}
          </div>
          {shown ? (
            <ul className="money-rows" aria-label={shortDate(picked)}>
              {shown.map((x, i) => (
                <li className="money-row money-row-tight" key={`${x.kind}-${x.id}-${i}`}>
                  <span className="money-row-main">
                    <span className="money-row-name">{x.name}</span>
                    <span className={`money-row-sub money-bills-state is-${x.state}`}>
                      {KIND_WORDS[x.kind]} · {STATE_WORDS[x.state]}
                      {x.state === 'different' ? ` (usually ${usd(x.expected)})` : ''}
                    </span>
                  </span>
                  <span className={`money-row-amount${x.kind === 'income' ? ' money-in' : ''}`}>
                    {x.kind === 'income' ? '+' : ''}{usd(x.amount)}
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="money-dim money-small">Tap a day for what’s on it. Each mark is the most pressing thing that day.</p>
          )}
        </>
      )}
    </Fold>
  );
}
