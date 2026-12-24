import { useEffect, useId, useMemo, useState } from 'react';
import { money } from '../../shared/api.js';
import Icon from '../../shared/Icon.jsx';
import Fold from '../../shared/Fold.jsx';
import Sheet from '../../shared/Sheet.jsx';
import { dateWithYear, monthName, ownerLabel, partnerOwn, shortDate, usd } from './lib.js';
import { plan } from './payoff.js';
import { Term } from './terms.jsx';

/**
 * Debts and the payoff planner (roadmap X11, Nov 7). Monarch's Pay Down
 * Goals (Jun 2026) and Undebt.it are the models: every card and loan with
 * what it costs, then avalanche against snowball with an extra amount a
 * month, each with its interest and its debt-free month, and the plan month
 * by month.
 *
 * GET /debts (apps/money/debts.py) gives the debts from what the daily sync
 * keeps: a card's rate and minimum from its latest statement, a loan's
 * from Plaid's Liabilities (migration 022). The plan is worked out here
 * (payoff.js) so a typed amount answers at once. A rate the bank didn't
 * share can be typed for the plan; it is used here and never saved.
 *
 * Words carry every comparison ("Costs $210 less", "Paid off Jun 2027"),
 * never a color alone. Read-only: nothing here pays anything. The partner's
 * own cards and loans are listed apart, out of the total and the plan.
 */

const METHODS = [
  ['avalanche', 'Avalanche', 'Highest rate first'],
  ['snowball', 'Snowball', 'Smallest balance first'],
];
// Months the schedule lists before "Show all".
const SCHEDULE_PAGE = 24;

const rateWords = (rate) => (rate == null ? null : `${Number(rate).toLocaleString('en-US', { maximumFractionDigits: 3 })}%`);

/** "2 years 4 months", "8 months". */
export function spanWords(months) {
  if (months == null) return '';
  const y = Math.floor(months / 12);
  const m = months % 12;
  return [y ? `${y} ${y === 1 ? 'year' : 'years'}` : '', m || !y ? `${m} ${m === 1 ? 'month' : 'months'}` : '']
    .filter(Boolean).join(' ');
}

function debtLine(d) {
  return [
    // "Mortgage · Mortgage" says nothing twice.
    d.kind_words !== d.name ? d.kind_words : '',
    d.rate != null ? `${rateWords(d.rate)} APR` : 'rate not shared',
    d.minimum != null ? `${usd(d.minimum, { whole: d.minimum >= 100 || Number.isInteger(d.minimum) })} minimum` : '',
    d.due ? `due ${shortDate(d.due)}` : '',
    ownerLabel(d.owner) || '',
  ].filter(Boolean).join(' · ');
}

function DebtRow({ d, onOpen }) {
  return (
    <li>
      <button type="button" className="money-row money-row-tight money-row-open" onClick={onOpen}
        aria-label={`${d.name}${d.mask ? ` ending ${d.mask}` : ''}: ${usd(d.balance, { whole: true })} owed${d.overdue ? ', past due' : ''}, open Debts`}>
        <span className="money-row-main">
          <span className="money-row-name">{d.name}{d.mask ? ` ••${d.mask}` : ''}</span>
          <span className="money-row-sub">
            {d.overdue && <strong className="money-debt-late">Past due · </strong>}
            {debtLine(d)}
          </span>
        </span>
        <span className="money-row-amount">{usd(d.balance, { whole: true })}</span>
      </button>
    </li>
  );
}

/** The one-line verdict on a plan. */
function planWords(p) {
  if (!p.done) return 'Not paid off in 50 years at this amount: the payments don’t outrun the interest';
  return `Debt-free ${monthName(p.debtFree)} · ${spanWords(p.months)} · ${usd(p.interest, { whole: true })} interest`;
}

function Compare({ plans, method, onPick }) {
  const [a, b] = METHODS.map(([id]) => plans[id]);
  const cheaper = a.done && b.done && Math.abs(a.interest - b.interest) >= 1
    ? (a.interest < b.interest ? 'avalanche' : 'snowball') : null;
  const gap = cheaper ? Math.abs(a.interest - b.interest) : 0;
  return (
    <div className="money-debt-methods" role="group" aria-label="How to pay them off">
      {METHODS.map(([id, name, rule]) => {
        const p = plans[id];
        return (
          <button key={id} type="button" className="money-debt-method" aria-pressed={method === id} onClick={() => onPick(id)}>
            <span className="money-debt-method-name">{name}{method === id ? <span className="money-dim"> · chosen</span> : null}</span>
            <span className="money-row-sub">{rule}</span>
            <span className="money-debt-method-result">{planWords(p)}</span>
            {cheaper === id && <span className="money-row-sub"><strong>Costs {usd(gap, { whole: true })} less</strong></span>}
            {cheaper && cheaper !== id && <span className="money-row-sub">Costs {usd(gap, { whole: true })} more</span>}
            {!cheaper && a.done && b.done && <span className="money-row-sub">Same interest either way</span>}
          </button>
        );
      })}
    </div>
  );
}

function Schedule({ p, names }) {
  const [shown, setShown] = useState(SCHEDULE_PAGE);
  const rows = p.schedule.slice(0, shown);
  return (
    <Fold id="money:debt-schedule" title="Month by month" count={p.schedule.length} level={3} titleClassName="money-h3"
      defaultOpen={false} summary={p.schedule[0] ? `${monthName(p.schedule[0].month)}: ${usd(p.schedule[0].paid, { whole: true })} paid, ${usd(p.schedule[0].interest, { whole: true })} of it interest` : ''}>
      <ul className="money-rows" aria-label="The plan, month by month">
        {rows.map((m) => (
          <li key={m.month} className="money-row money-row-tight">
            <span className="money-row-main">
              <span className="money-row-name">{monthName(m.month)}</span>
              <span className="money-row-sub">
                {Object.entries(m.payments).map(([id, amount]) => `${names[id]} ${usd(amount, { whole: true })}`).join(' · ')}
              </span>
              <span className="money-row-sub">{usd(m.interest, { whole: true })} interest · {usd(m.left, { whole: true })} left after</span>
            </span>
            <span className="money-row-amount">{usd(m.paid, { whole: true })}</span>
          </li>
        ))}
      </ul>
      {p.schedule.length > shown && (
        <button type="button" className="money-link" onClick={() => setShown(p.schedule.length)}>
          Show all {p.schedule.length} months
        </button>
      )}
    </Fold>
  );
}

function DebtDetails({ items, inPlan, onToggle }) {
  return (
    <Fold id="money:debt-every" title="Every debt" count={items.length} level={3} titleClassName="money-h3" defaultOpen={false}
      summary={items.filter((d) => inPlan[d.id]).length === items.length ? 'All in the plan'
        : `${items.filter((d) => inPlan[d.id]).length} of ${items.length} in the plan`}>
      <ul className="money-rows" aria-label="Every debt">
        {items.map((d) => (
          <li key={d.id} className="money-debt-detail">
            <div className="money-hold-account">
              <h4 className="money-h3">{d.name}{d.mask ? ` ••${d.mask}` : ''}</h4>
              <span className="money-row-amount">{usd(d.balance)}</span>
            </div>
            <dl className="money-sum">
              <div><dt>Kind</dt><dd>{[d.kind_words, d.kind_name, ownerLabel(d.owner)].filter(Boolean).join(' · ')}</dd></div>
              <div>
                <dt><Term id="apr">Rate (APR)</Term></dt>
                <dd>{d.rate != null ? `${rateWords(d.rate)}${d.rate_type ? ` ${d.rate_type}` : ''} · from the ${d.rate_from === 'statement' ? 'statement' : 'lender'}` : 'Not shared'}</dd>
              </div>
              <div><dt><Term id="minimum">Payment</Term></dt><dd>{d.minimum != null ? `${usd(d.minimum)} minimum` : 'Not shared'}{d.due ? ` · due ${shortDate(d.due)}` : ''}</dd></div>
              {d.overdue && <div><dt>Status</dt><dd><strong className="money-debt-late">Past due</strong></dd></div>}
              {d.limit != null && <div><dt><Term id="limitUsed">Limit used</Term></dt><dd>{Math.round(d.used * 100)}% of {usd(d.limit, { whole: true })}</dd></div>}
              {d.original != null && (
                <div>
                  <dt>Borrowed</dt>
                  <dd>{usd(d.original, { whole: true })}{d.original > d.balance ? ` · ${Math.round((1 - d.balance / d.original) * 100)}% paid down` : ''}</dd>
                </div>
              )}
              {(d.interest_paid || []).map((y) => (
                <div key={y.year}><dt>Interest paid in {y.year}</dt><dd>{usd(y.paid)} · from the lender {dateWithYear(y.read_on)}</dd></div>
              ))}
              {d.payoff && <div><dt>Lender’s payoff date</dt><dd>{dateWithYear(d.payoff)}</dd></div>}
              {d.term && <div><dt>Term</dt><dd>{d.term}</dd></div>}
            </dl>
            <label className="money-debt-include">
              <input type="checkbox" checked={Boolean(inPlan[d.id])} onChange={() => onToggle(d.id)} />
              In the plan
            </label>
          </li>
        ))}
      </ul>
    </Fold>
  );
}

/** The partner's own cards and loans: hers, listed apart, never in the total or the plan (debts.py). */
function PartnersDebts({ items }) {
  const whose = partnerOwn();
  return (
    <>
      <h3 className="money-h3">{whose} own</h3>
      <ul className="money-rows" aria-label={`${whose} own debts`}>
        {items.map((d) => (
          <li key={d.id} className="money-row money-row-tight">
            <span className="money-row-main">
              <span className="money-row-name">{d.name}{d.mask ? ` ••${d.mask}` : ''}</span>
              <span className="money-row-sub">{debtLine({ ...d, owner: 'me' })}</span>
            </span>
            <span className="money-row-amount">{usd(d.balance, { whole: true })}</span>
          </li>
        ))}
      </ul>
      <p className="money-dim money-small">{whose} own cards and loans are left out of the total and the plan; joint ones count.</p>
    </>
  );
}

export function DebtSheet({ data, open, onClose }) {
  const items = useMemo(() => data?.items || [], [data]);
  const [method, setMethod] = useState('avalanche');
  const [extra, setExtra] = useState('');
  // Rates typed for debts whose bank shared none: for this plan only.
  const [rates, setRates] = useState({});
  // A mortgage starts left out: thirty years of it would swamp the plan.
  const [picked, setInPlan] = useState({});
  const inPlan = Object.fromEntries(items.map((d) => [d.id, picked[d.id] ?? d.kind !== 'mortgage']));
  const extraId = useId();
  const start = String(data?.today || '').slice(0, 7);
  const chosen = items.filter((d) => inPlan[d.id]).map((d) => ({
    ...d, rate: d.rate ?? (rates[d.id] !== undefined && rates[d.id] !== '' ? Number(rates[d.id]) : null),
  }));
  const more = Math.max(0, Number(String(extra).replace(/[$,\s]/g, '')) || 0);
  const plans = {
    avalanche: plan(chosen, { method: 'avalanche', extra: more, start }),
    snowball: plan(chosen, { method: 'snowball', extra: more, start }),
  };
  const p = plans[method];
  const base = more > 0 ? plan(chosen, { method, extra: 0, start }) : null;
  const names = Object.fromEntries(items.map((d) => [d.id, d.name]));
  const unrated = items.filter((d) => d.rate == null && inPlan[d.id]);
  const owed = chosen.reduce((s, d) => s + d.balance, 0);
  return (
    <Sheet open={open} onClose={onClose} title="Debts" titleId="money-debts-sheet" scope="section-money" closeLabel="Close debts">
      {open && data && (
        <div className="money-stack">
          <div className="money-stat">
            <p className="money-big-2">{usd(data.total, { whole: true })}</p>
            <p className="money-stat-note">
              Owed on {items.length} {items.length === 1 ? 'debt' : 'debts'}
              {data.cards_used != null ? ` · cards ${Math.round(data.cards_used * 100)}% of their limits` : ''}
            </p>
          </div>

          {chosen.length === 0 ? (
            <p className="money-dim">Nothing in the plan. Add a debt under Every debt.</p>
          ) : (
            <>
              <label className="money-field" htmlFor={extraId}>
                <span className="money-label">Extra each month, on top of {usd(p.budget - more, { whole: true })} in minimums</span>
                <input id={extraId} className="money-input" inputMode="decimal" autoComplete="off" placeholder="$0"
                  value={extra} onChange={(e) => setExtra(e.target.value)} />
              </label>
              {unrated.map((d) => (
                <label key={d.id} className="money-field">
                  <span className="money-label">Rate for {d.name} (the bank didn’t share it), APR %</span>
                  <input className="money-input" inputMode="decimal" autoComplete="off" placeholder="Counted as 0%"
                    value={rates[d.id] ?? ''} onChange={(e) => setRates((r) => ({ ...r, [d.id]: e.target.value.replace(/[%\s]/g, '') }))} />
                </label>
              ))}

              <Compare plans={plans} method={method} onPick={setMethod} />

              {base && p.done && base.done && (
                <p className="money-stat-note">
                  {usd(more, { whole: true })} more a month: debt-free {spanWords(base.months - p.months) || 'no'} sooner
                  and {usd(base.interest - p.interest, { whole: true })} less interest than minimums alone.
                </p>
              )}
              {base && p.done && !base.done && (
                <p className="money-stat-note">Minimums alone would never pay these off; {usd(more, { whole: true })} more a month does.</p>
              )}

              <h3 className="money-h3">Paid off in this order</h3>
              <ol className="money-rows" aria-label={`${METHODS.find(([id]) => id === method)[1]} order`}>
                {p.order.map((o, i) => (
                  <li key={o.id} className="money-row money-row-tight">
                    <span className="money-row-main">
                      <span className="money-row-name">{i + 1}. {o.name}</span>
                      <span className="money-row-sub">{o.month ? `Paid off ${monthName(o.month)}` : 'Not paid off in 50 years'}</span>
                    </span>
                    <span className="money-row-amount">{o.months != null ? spanWords(o.months) : ''}</span>
                  </li>
                ))}
              </ol>
              <Schedule key={`${method}-${more}`} p={p} names={names} />
              <p className="money-dim money-small">
                {usd(owed, { whole: true })} in the plan. Each month pays every minimum, then the rest to the next debt in the order; a paid-off debt’s minimum moves to the next. Assumes today’s rates and nothing new borrowed.
                {p.estimated.length > 0 ? ` ${p.estimated.length === 1 ? 'One minimum is' : `${p.estimated.length} minimums are`} estimated (1% of the balance plus interest, at least $25).` : ''}
                {p.unrated.length > 0 ? ` ${p.unrated.length === 1 ? 'One debt has' : `${p.unrated.length} debts have`} no rate, so ${p.unrated.length === 1 ? 'its' : 'their'} interest isn’t counted.` : ''}
              </p>
            </>
          )}

          <DebtDetails items={items} inPlan={inPlan} onToggle={(id) => setInPlan((was) => ({ ...was, [id]: !inPlan[id] }))} />
          {data.partners?.length > 0 && <PartnersDebts items={data.partners} />}
          <p className="money-dim money-small">Read-only: nothing here pays anything. Balances and rates come from the banks once a day.</p>
        </div>
      )}
    </Sheet>
  );
}

/** Overview's Debts card: what is owed, the largest few, and the planner behind them. */
export default function Debts() {
  const [data, setData] = useState(null);
  const [open, setOpen] = useState(false);
  useEffect(() => {
    let live = true;
    money.get('/debts').then((d) => { if (live) setData(d && Array.isArray(d.items) ? d : null); })
      .catch(() => { if (live) setData(null); });
    return () => { live = false; };
  }, []);
  if (!data?.items?.length) return null;
  const top = data.items.slice(0, 4);
  return (
    <section className="money-panel" aria-labelledby="money-debts">
      <div className="money-card-head">
        <h2 className="money-h2" id="money-debts"><Icon name="calendar" className="money-h2-icon" />Debts</h2>
      </div>
      <p className="money-big-2">{usd(data.total, { whole: true })}</p>
      <p className="money-stat-note">
        {data.items.length} {data.items.length === 1 ? 'debt' : 'debts'}
        {data.minimums > 0 ? ` · ${usd(data.minimums, { whole: true })} a month in minimums` : ''}
        {data.paid_off > 0 ? ` · ${data.paid_off} paid off` : ''}
      </p>
      <ul className="money-rows">
        {top.map((d) => <DebtRow key={d.id} d={d} onOpen={() => setOpen(true)} />)}
      </ul>
      <button type="button" className="btn money-explain" onClick={() => setOpen(true)}>
        {data.items.length > top.length ? `See all ${data.items.length} and plan the payoff` : 'Plan the payoff'}
      </button>
      <DebtSheet data={data} open={open} onClose={() => setOpen(false)} />
    </section>
  );
}
