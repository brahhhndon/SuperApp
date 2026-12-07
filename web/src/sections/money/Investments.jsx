import { useEffect, useState } from 'react';
import { money } from '../../shared/api.js';
import Sheet from '../../shared/Sheet.jsx';
import Icon from '../../shared/Icon.jsx';
import Fold from '../../shared/Fold.jsx';
import Pending, { usePending } from '../../shared/Pending.jsx';
import { Sparkline } from './Pace.jsx';
import PortfolioSummary, { DayChange } from './Portfolio.jsx';
import Staking from './Staking.jsx';
import TaxYear, { TaxLots } from './TaxYear.jsx';
import { Term } from './terms.jsx';
import { costMissing, dateWithYear, gainWords, holdingLine, shortDate, unitPrice, units, usd } from './lib.js';

/**
 * Investments: every holding, and one holding's detail (2026-11-06:
 * "This only shows a partial view of the investments I have in those
 * accounts, where are the others? How do I dive deeper into a stock?").
 *
 * One sheet that never stacks: the list of every holding grouped by account,
 * or one holding (its cost, how far up or down, its share, where it is held
 * and its activity), with a way back to the list when it was opened from
 * there. Only what the syncs already keep: no price feed, nothing that can
 * buy or sell. A gain is said in words and signs ("Up $500 (+33.3%)"),
 * never color alone; a cost the brokerage didn't share is said so, never $0.
 *
 * `view`: null (closed), `{ all: true }`, or `{ id, back }` where `back` says
 * the list is behind it.
 *
 * A holding's activity folds to its count and its latest line, the same for
 * every holding, and stays as you left it (Fold.jsx, Nov 7).
 *
 * Version 2 (roadmap X12, Portfolio.jsx): above the holdings, the day's
 * change, allocation, the S&P 500 comparison, gains and income, from
 * GET /holdings/summary, which Overview reads with /holdings and passes as
 * `summary`. Without it the sheet is as it was.
 *
 * Wave 4 (TaxYear.jsx): a holding's tax lots, and below Staking a tax year
 * with a Form 8949-style CSV. Estimates, said so.
 */

const ACTIVITY_PAGE = 50;

/** Up or down, in words, with a class that only adds color to them. */
function Gain({ gain, pct, whole = false, className = '' }) {
  const words = gainWords(gain, pct, { whole });
  if (!words) return null;
  const tone = gain > 0 ? ' money-gain' : gain < 0 ? ' money-loss' : '';
  return <span className={`${className}${tone}`.trim()}>{words}</span>;
}

/** A holding's second line on the right: its gain, cash, or the missing cost. */
function RowGain({ h }) {
  if (h.cash) return <span className="money-row-sub">Cash</span>;
  if (h.cost_basis == null) return <span className="money-row-sub">{costMissing(h.institution)}</span>;
  return <Gain gain={h.gain} pct={h.gain_pct} whole className="money-row-sub" />;
}

/** One holding as a row that opens it. */
export function HoldingRow({ h, onOpen, account = true }) {
  return (
    <li>
      <button type="button" className="money-row money-row-tight money-hold-open" onClick={() => onOpen(h.security_id)}
        aria-label={`${h.ticker || h.name}, ${usd(h.value, { whole: true })}: see what you paid and its activity`}>
        <span className="money-row-main">
          <span className="money-row-name">{h.ticker || h.name}</span>
          <span className="money-row-sub">{holdingLine(h, { account })}</span>
        </span>
        <span className="money-hold-figures">
          <span className="money-row-amount">{usd(h.value, { whole: true })}</span>
          <RowGain h={h} />
        </span>
      </button>
    </li>
  );
}

/**
 * The total's second line: how far above or below what you paid, over only
 * the holdings whose cost is known, and how many that leaves out. Cash and a
 * coin with no cost were counted as profit before (Nov 6).
 */
export function TotalGain({ holdings }) {
  if (holdings.gain == null) return null;
  const g = holdings.gain;
  const words = Math.abs(g) < 0.5 ? 'Even with what you paid'
    : `${usd(g, { whole: true })} ${g >= 0 ? 'above' : 'below'} what you paid`;
  const left = holdings.without_cost > 0
    ? `, leaving out ${holdings.without_cost} without a cost${holdings.items?.some((i) => i.cash) ? ' and cash' : ''}`
    : holdings.items?.some((i) => i.cash) ? ', leaving out cash' : '';
  return (
    <p className="money-stat-note">
      <span className={g > 0 ? 'money-gain' : g < 0 ? 'money-loss' : ''}>{words}</span>{left}
    </p>
  );
}

function AllHoldings({ holdings, summary, onOpen }) {
  return (
    <div className="money-stack-tight">
      <p className="money-big-2">{usd(holdings.value, { whole: true })}</p>
      <TotalGain holdings={holdings} />
      <DayChange change={summary?.day_change} />
      <PortfolioSummary summary={summary} />
      {/* Coinbase's rewards, per coin, month and year (roadmap X13). */}
      <Staking />
      {/* Sales by term, income and a Form 8949-style CSV (roadmap L3): estimates. */}
      <TaxYear />
      <p className="money-dim money-small">As of {shortDate(holdings.day)} · {holdings.count} holdings, largest first</p>
      {(holdings.accounts || []).map((a) => {
        const items = holdings.items.filter((h) => h.account_id === a.id);
        return (
          <section key={a.id} className="money-group" aria-labelledby={`money-inv-${a.id}`}>
            <div className="money-hold-account">
              <h3 className="money-h3" id={`money-inv-${a.id}`}>
                {a.name}{a.institution && a.institution !== a.name ? <span className="money-dim"> · {a.institution}</span> : null}
              </h3>
              <span className="money-row-amount">{usd(a.value, { whole: true })}</span>
            </div>
            <p className="money-row-sub">
              {a.count} {a.count === 1 ? 'holding' : 'holdings'}
              {a.gain != null && <> · <Gain gain={a.gain} pct={a.gain_pct} whole /></>}
              {a.without_cost > 0 && ` · ${a.without_cost} without a cost`}
            </p>
            <ul className="money-rows">
              {items.map((h) => <HoldingRow key={`${h.account_id}-${h.security_id}`} h={h} onOpen={onOpen} account={false} />)}
            </ul>
          </section>
        );
      })}
    </div>
  );
}

/** "Bought 5 shares at $150.00". */
function activityWords(a, security) {
  const amount = units(security, a.quantity);
  return [a.label, amount, a.price && amount ? `at ${unitPrice(a.price)}` : ''].filter(Boolean).join(' ');
}

/** One row of activity: what it was, its date, its amount. */
function ActivityRow({ a, security, accounts }) {
  const what = activityWords(a, security);
  return (
    <li className="money-row money-row-tight">
      <span className="money-row-main">
        <span className="money-row-name">{what}</span>
        <span className="money-row-sub">{dateWithYear(a.date)}{accounts > 1 ? ` · ${a.account_name}` : ''}</span>
      </span>
      <span className="money-row-amount">{a.amount != null ? usd(a.amount) : ''}</span>
    </li>
  );
}

function HoldingDetail({ id }) {
  const [detail, setDetail] = useState(null);
  const [error, setError] = useState('');
  const [shown, setShown] = useState(ACTIVITY_PAGE);
  const waiting = usePending(!detail && !error);
  useEffect(() => {
    let live = true;
    money.get(`/holdings/${encodeURIComponent(id)}`)
      .then((d) => { if (live) setDetail(d); })
      .catch((err) => { if (live) setError(err.message || 'Could not read this holding.'); });
    return () => { live = false; };
  }, [id]);

  if (error) return <p className="money-error" role="alert">{error}</p>;
  if (!detail) return waiting ? <Pending label="Reading this holding" /> : null;

  const sec = detail.security;
  const unit = sec.type === 'cryptocurrency' ? (sec.ticker || 'coin') : 'share';
  const missing = detail.positions.filter((p) => p.cost_basis == null).map((p) => p.institution);
  const history = (detail.history || []).map((h) => h.value);
  const newest = detail.activity?.[0];
  const latest = newest ? `${activityWords(newest, sec)}, ${dateWithYear(newest.date)}` : '';
  return (
    <div className="money-stack-tight">
      {sec.ticker && sec.name !== sec.ticker && <p className="money-dim">{sec.name}</p>}
      <p className="money-big-2">{usd(detail.value, { whole: true })}</p>
      {!detail.cash && (detail.gain != null
        ? <p className="money-stat-note"><Gain gain={detail.gain} pct={detail.gain_pct} /> since you bought</p>
        : detail.held && <p className="money-stat-note">{costMissing(missing[0])}, so there’s no gain to show.</p>)}
      {history.length > 1 && (
        <div className="money-stat money-stat-spark">
          <p className="money-dim money-small">Value each day since {shortDate(detail.history[0].day)}</p>
          <Sparkline values={history} label={`${sec.ticker || sec.name}'s value, ${usd(history[0], { whole: true })} on ${shortDate(detail.history[0].day)} to ${usd(history.at(-1), { whole: true })} now`} />
        </div>
      )}

      {detail.held ? (
        <dl className="money-sum">
          {!detail.cash && <div><dt>You hold</dt><dd>{units(sec, detail.quantity)}</dd></div>}
          {!detail.cash && detail.price != null && (
            <div><dt>Price <span className="money-dim">· {shortDate(detail.price_as_of || detail.day)}</span></dt><dd>{unitPrice(detail.price)}</dd></div>
          )}
          <div><dt>Value</dt><dd>{usd(detail.value)}</dd></div>
          {!detail.cash && (detail.cost_basis != null ? (
            <>
              <div><dt><Term id="costBasis">What you paid{detail.complete_cost ? '' : ' (part)'}</Term></dt><dd>{usd(detail.cost_basis)}</dd></div>
              {detail.avg_cost != null && <div><dt>Average cost a {unit}</dt><dd>{unitPrice(detail.avg_cost)}</dd></div>}
              <div><dt><Term id="unrealized">Up or down</Term></dt><dd><Gain gain={detail.gain} pct={detail.gain_pct} /></dd></div>
            </>
          ) : (
            <div><dt>What you paid</dt><dd>{costMissing(missing[0])}</dd></div>
          ))}
          <div><dt>Share of your investments</dt><dd>{(detail.share * 100).toLocaleString('en-US', { maximumFractionDigits: 1 })}%</dd></div>
          <div>
            <dt>Held in</dt>
            <dd className="money-hold-in">
              {detail.positions.map((p) => (
                <span key={p.account_id}>
                  {p.account_name}{p.institution && p.institution !== p.account_name ? ` (${p.institution})` : ''}
                  {detail.positions.length > 1 && !detail.cash ? ` · ${units(sec, p.quantity)}` : ''}
                </span>
              ))}
            </dd>
          </div>
        </dl>
      ) : (
        <p className="money-dim">Not held any more; its activity is below.</p>
      )}

      {/* Its lots, short or long term (roadmap N21): the brokerage's, or assumed. */}
      {!detail.cash && <TaxLots lots={detail.tax_lots} security={sec} />}

      {!detail.cash && (
        <Fold id="money:holding-activity" title="Activity" count={detail.activity.length || null} level={3}
          titleClassName="money-h3" summary={latest ? `Latest: ${latest}` : ''}>
          {detail.activity.length === 0 ? (
            <p className="money-dim">No buys, sells or dividends in what {detail.reach[0]?.institution || 'the brokerage'} has shared.</p>
          ) : (
            <ul className="money-rows" aria-label={`${sec.ticker || sec.name} activity, newest first`}>
              {detail.activity.slice(0, shown).map((a) => (
                <ActivityRow key={a.id} a={a} security={sec} accounts={detail.positions.length} />
              ))}
            </ul>
          )}
          {detail.activity.length > shown && (
            <button type="button" className="money-link" onClick={() => setShown(detail.activity.length)}>
              Show all {detail.activity.length}
            </button>
          )}
          {detail.reach.map((r) => (
            <p key={r.institution} className="money-dim money-small">
              {r.institution} shares only its last two years of activity, back to {dateWithYear(r.since)}; anything earlier isn’t here.
            </p>
          ))}
        </Fold>
      )}
    </div>
  );
}

export default function InvestmentsSheet({ holdings, summary, view, onView, onClose }) {
  const open = Boolean(view);
  const detail = view?.id ? holdings.items.find((h) => h.security_id === view.id) : null;
  const title = view?.id ? (detail?.ticker || detail?.name || 'Holding') : 'Investments';
  return (
    <Sheet open={open} onClose={onClose} title={title} titleId="money-inv-title" scope="section-money"
      closeLabel={view?.id ? 'Close holding' : 'Close investments'}
      head={view?.back ? (
        <button type="button" className="money-link money-hold-back" onClick={() => onView({ all: true })}>
          <Icon name="back" /> All investments
        </button>
      ) : null}>
      {view?.id ? <HoldingDetail key={view.id} id={view.id} /> : open && (
        <AllHoldings holdings={holdings} summary={summary} onOpen={(id) => onView({ id, back: true })} />
      )}
      {open && <p className="money-dim money-small money-hold-readonly">Read-only: nothing here can buy or sell.</p>}
    </Sheet>
  );
}
