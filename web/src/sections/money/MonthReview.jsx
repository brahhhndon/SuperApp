import { useEffect, useState } from 'react';
import { Link } from 'react-router';
import { money } from '../../shared/api.js';
import Icon from '../../shared/Icon.jsx';
import { monthName, shortDate, usd } from './lib.js';
import { spendingLink } from './activityFilters.js';

/**
 * A month in review (Copilot's Month in Review, the owner's pick on
 * 2026-11-05): what came in and went out, what stood out against a usual
 * month, targets met, what changed in Recurring, the biggest purchases, date
 * nights, trips and net worth. Every line is the server's arithmetic
 * (apps/money/insights.py `month_review`); no model writes any of it, and a
 * private purchase is never named.
 *
 * On Overview for the first two weeks of a month, about the month before;
 * from Spending for any month that's over.
 */

const pct = (rate) => `${Math.round(rate * 100)}%`;

export function ReviewBody({ review }) {
  const r = review;
  const flow = r.cashflow;
  const lines = [];
  // The three numbers add up (in less out is kept); spending, which leaves
  // out rent and bills, is the sentence under them.
  const spending = `Spending was ${usd(r.spent, { whole: true })}`;
  if (r.usual != null) {
    const diff = r.spent - r.usual;
    lines.push(Math.abs(diff) < 1 ? `${spending}, about a usual month.`
      : `${spending}, ${usd(Math.abs(diff), { whole: true })} ${diff > 0 ? 'more' : 'less'} than a usual month (${usd(r.usual, { whole: true })}).`);
  } else {
    lines.push(`${spending}.`);
  }
  return (
    <div className="money-review">
      <dl className="money-review-numbers">
        <div><dt>Came in</dt><dd>{usd(flow.income, { whole: true })}</dd></div>
        <div><dt>Went out</dt><dd>{usd(flow.out, { whole: true })}</dd></div>
        <div>
          <dt>Kept</dt>
          <dd>{flow.kept < 0 ? '−' : ''}{usd(flow.kept, { whole: true })}{flow.rate != null ? ` · ${pct(flow.rate)}` : ''}</dd>
        </div>
      </dl>
      {lines.map((l) => <p className="money-dim" key={l}>{l}</p>)}

      {(r.over.length > 0 || r.under.length > 0) && (
        <ul className="money-rows">
          {/* Each opens the month's purchases in that category (roadmap N11). */}
          {[...r.over.map((c) => ['o', c]), ...r.under.map((c) => ['u', c])].map(([side, c]) => (
            <li key={`${side}${c.id}`}>
              <Link className="money-row money-row-open" to={{ search: spendingLink(c.id, r.month), hash: '#activity' }}>
                <span className="money-row-main">
                  <span className="money-row-name">{c.name}</span>
                  {side === 'o'
                    ? <span className="money-row-sub money-up">{usd(c.spent - c.usual, { whole: true })} above usual</span>
                    : <span className="money-row-sub">{usd(c.usual - c.spent, { whole: true })} below usual</span>}
                </span>
                <span className="money-row-amount">{usd(c.spent, { whole: true })}</span>
              </Link>
            </li>
          ))}
        </ul>
      )}

      {r.targets.length > 0 && (
        <p className="money-dim">
          Targets: {r.targets.filter((t) => t.met).length} of {r.targets.length} met
          {r.targets.some((t) => !t.met) ? ` (over: ${r.targets.filter((t) => !t.met).map((t) => t.name).join(', ')})` : ''}.
        </p>
      )}
      {r.new_recurring.length > 0 && (
        <p className="money-dim">New on a rhythm: {r.new_recurring.map((s) => `${s.name} ${usd(s.amount)}`).join(', ')}.</p>
      )}
      {r.price_changes.length > 0 && (
        <p className="money-dim">
          Price changes: {r.price_changes.map((p) => `${p.name} ${usd(p.from)} to ${usd(p.to)}`).join(', ')}.
        </p>
      )}
      {r.date_nights.count > 0 && (
        <p className="money-dim">
          {r.date_nights.count} date {r.date_nights.count === 1 ? 'night' : 'nights'}, {usd(r.date_nights.total, { whole: true })}.
        </p>
      )}
      {r.trips.map((t) => (
        <p className="money-dim" key={t.id}>{t.name}: {usd(t.total, { whole: true })} in all.</p>
      ))}
      {r.biggest.length > 0 && (
        <p className="money-dim">
          Biggest: {r.biggest.map((b) => `${b.name} ${usd(b.amount, { whole: true })} (${shortDate(b.date)})`).join(', ')}.
        </p>
      )}
      {r.net_worth && (
        <p className="money-dim">
          Net worth {r.net_worth.change >= 0 ? 'up' : 'down'} {usd(r.net_worth.change, { whole: true })},
          {' '}to {usd(r.net_worth.to, { whole: true })}{r.net_worth.added ? `, not counting ${r.net_worth.added === 1 ? 'the account' : `the ${r.net_worth.added} accounts`} added` : ''}.
        </p>
      )}
    </div>
  );
}

/** `month` null is last month; `skip` asks nothing (a sheet still closed). */
export function useMonthReview(month, { skip = false } = {}) {
  const [review, setReview] = useState(null);
  const [error, setError] = useState('');
  useEffect(() => {
    if (skip) return undefined;
    let live = true;
    money.get('/month-review', { params: month ? { month } : undefined })
      .then((r) => { if (live) { setReview(r); setError(''); } })
      .catch((err) => { if (live) setError(err.message || 'Could not read the month.'); });
    return () => { live = false; };
  }, [month, skip]);
  return { review, error };
}

/** Overview's card: last month, for the first two weeks of this one. */
export default function MonthReviewCard({ today }) {
  const { review } = useMonthReview(null);
  const day = Number(String(today || '').slice(8, 10)) || 1;
  if (!review?.cashflow || day > 14 || (!review.purchases && !review.cashflow.income)) return null;
  return (
    <section className="money-card" aria-labelledby="money-review-h">
      <div className="money-card-head">
        <h2 className="money-h2" id="money-review-h"><Icon name="calendar" className="money-h2-icon" />{monthName(review.month)} in review</h2>
        <Link className="money-link" to={{ search: `?month=${review.month}`, hash: '#spending' }}>Spending</Link>
      </div>
      <ReviewBody review={review} />
    </section>
  );
}
