import { useEffect, useState } from 'react';
import { money } from '../../shared/api.js';
import Sheet from '../../shared/Sheet.jsx';
import Icon from '../../shared/Icon.jsx';
import { partnerOwn, shortDate, usd } from './lib.js';

/**
 * Left to spend this month (roadmap X9; Monarch's Flex number, Simplifi's
 * per-day "can spend"): what comes in this month, less the bills still to
 * come, less what's been spent, less what budgets still keep. Every other
 * category shares what's left as one pool, with a per-day figure for the
 * days left. The server does the sum (apps/money/left.py); the sheet says it
 * in words and lists each line, so it can be checked by hand.
 *
 * Beside Safe to spend, not instead of it: that one is checking until
 * payday, this one is the whole month. A private purchase counts and is
 * never named; the partner's own accounts are left out, as everywhere,
 * except in what a budget has used: a budget is for both people.
 */
function signed(amount) {
  return `${amount < 0 ? '−' : ''}${usd(amount, { whole: true })}`;
}

// A line's date, or for every private shop's dates together (one line, no
// dates: a date would point at the shop) how many there are.
function when(x) {
  const about = x.variable ? ' · about' : '';
  return x.private ? `${x.count} still to come, not named${about}` : `${shortDate(x.date)}${about}`;
}

function Line({ name, sub, amount, minus = false, plus = false }) {
  return (
    <div>
      <dt>{name}{sub ? <span className="money-dim"> · {sub}</span> : null}</dt>
      <dd>{minus ? '−' : plus ? '+' : ''}{usd(amount)}</dd>
    </div>
  );
}

export function WorkedOut({ data, open, onClose }) {
  const d = data;
  const days = `${d.days_left} ${d.days_left === 1 ? 'day' : 'days'}`;
  return (
    <Sheet open={open} onClose={onClose} title="Left to spend, worked out" titleId="money-left-title" scope="section-money">
      <p>
        What comes in this month, less the bills still to come, less what you’ve spent so far, less what your
        budgets still keep. What’s left is one pool for every category without a budget:{' '}
        <strong>{signed(d.left)}</strong>
        {d.left > 0 ? `, about ${usd(d.per_day, { whole: true })} a day for the ${days} left, today included.` : '.'}
      </p>
      <dl className="money-sum">
        <Line name="Came in so far" amount={d.income.received} plus />
        {d.income.expected.map((x, i) => (
          <Line key={`in-${x.date}-${i}`} name={x.name} sub={when(x)} amount={x.amount} plus />
        ))}
        <div className="money-sum-total"><dt>Coming in this month</dt><dd>{usd(d.income.total)}</dd></div>
        {d.bills.map((x, i) => (
          <Line key={`out-${x.date}-${i}`} name={x.name} sub={when(x)} amount={x.amount} minus />
        ))}
        {d.bills.length === 0 && <Line name="No bills still to come" amount={0} />}
        <Line name="Spent so far" sub={d.budgets.length ? `${usd(d.spent_budgeted, { whole: true })} with a budget, ${usd(d.spent_flexible, { whole: true })} without` : 'bills and refunds included'}
          amount={d.spent} minus />
        {d.budgets.map((b) => (
          <Line key={b.id} name={`Kept for ${b.name}`}
            sub={`${usd(b.available, { whole: true })} budget, ${usd(b.spent, { whole: true })} spent${b.coming > 0 ? `, ${usd(b.coming, { whole: true })} still to come` : ''}${b.kept === 0 && b.spent + b.coming > b.available ? ': gone over' : ''}`}
            amount={b.kept} minus />
        ))}
        <div className="money-sum-total"><dt>Left to spend</dt><dd>{signed(d.left)}</dd></div>
      </dl>
      <p className="money-dim money-small">A paycheck or bill counts once: a date with a payment near it has come, and is in what came in or what you’ve spent.</p>
      <p className="money-dim money-small">Card statements and payments aren’t bills here: the purchases on the card already count as spent. Moves between your own accounts, and what you file under Saving, aren’t spending.</p>
      {d.budgets.length > 0 && <p className="money-dim money-small">A budget gone over keeps nothing, and what’s over comes out of the pool.</p>}
      {d.partner_left_out && <p className="money-dim money-small">{partnerOwn()} own accounts are left out; joint ones count.</p>}
      {d.partner_left_out && d.budgets.length > 0 && (
        <p className="money-dim money-small">A budget counts both people’s spending in its category, so it can show more spent than “Spent so far” does. That only lowers what it keeps.</p>
      )}
      <p className="money-dim money-small">Private purchases count in every total and are never named here.</p>
    </Sheet>
  );
}

export default function LeftToSpend() {
  const [data, setData] = useState(null);
  const [open, setOpen] = useState(false);
  useEffect(() => {
    let live = true;
    money.get('/left-to-spend').then((d) => { if (live) setData(d); }).catch(() => {});
    return () => { live = false; };
  }, []);
  // Nothing until the sum arrives; a failure leaves the card out, as the
  // Overview's other self-loading cards do.
  if (!data?.income) return null;
  const over = data.left < 0;
  const days = `${data.days_left} ${data.days_left === 1 ? 'day' : 'days'}`;
  return (
    <section className="money-card" aria-labelledby="money-left">
      <div className="money-card-head">
        <h2 className="money-h2" id="money-left"><Icon name="calendar" className="money-h2-icon" />Left to spend this month</h2>
      </div>
      {!data.ready ? (
        <p className="money-dim">
          This needs a paycheck: none has come in this month, and none is on a rhythm yet. Once one is, this is
          what’s left after bills and budgets.
        </p>
      ) : (
        <>
          <div className="money-stat">
            <p className="money-big-2">{signed(data.left)}</p>
            {over ? (
              <p className="money-stat-note money-up" role="status">
                <Icon name="clock" /> Over by {usd(data.left, { whole: true })} for the month
              </p>
            ) : (
              <p className="money-stat-note">About {usd(data.per_day, { whole: true })} a day for {days}, through {shortDate(data.last_day)}</p>
            )}
          </div>
          <p className="money-dim money-small">
            In {usd(data.income.total, { whole: true })} · bills still to come {usd(data.bills_total, { whole: true })}
            {' '}· spent {usd(data.spent, { whole: true })}{data.kept > 0 ? ` · budgets keep ${usd(data.kept, { whole: true })}` : ''}
          </p>
          <button type="button" className="btn money-explain" onClick={() => setOpen(true)}>How it’s worked out</button>
          <WorkedOut data={data} open={open} onClose={() => setOpen(false)} />
        </>
      )}
    </section>
  );
}
