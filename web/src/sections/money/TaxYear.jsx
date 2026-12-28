import { useEffect, useState } from 'react';
import Sheet from '../../shared/Sheet.jsx';
import Pending, { usePending } from '../../shared/Pending.jsx';
import { money } from '../../shared/api.js';
import Fold from '../../shared/Fold.jsx';
import Icon from '../../shared/Icon.jsx';
import { isPartner } from '../../shared/viewer.js';
import { dateWithYear, moveWords, saveCsv, units, usd } from './lib.js';

/**
 * Tax lots and a tax year (roadmap N21 then L3, Wave 4; apps/money/taxes.py).
 *
 * `TaxLots`, in one holding's sheet: each lot with the date it was bought,
 * how much, what it cost, how far up or down, and short or long term with the
 * days until it is long-term. Each account's lots say where they came from:
 * the brokerage's own, assumed first in, first out from the activity kept, or
 * a total cost only (Plaid often gives only that), and what is missing.
 *
 * `TaxYear`, folded in the Investments sheet, and `TaxSheet`, the same on its own: one year's sales by short and long
 * term, possible wash sales flagged (never adjusted), dividends, interest
 * (each bank's named, to match its 1099-INT) and Coinbase's rewards, and a Form 8949-style CSV. Every figure is an estimate
 * and the screen says to check the 1099-B. His only: the route isn't on the
 * partner's allow-list, so her screen doesn't ask.
 *
 * `TaxLink` opens that sheet from Overview (January to April 15) and from a year in Spending: the
 * Investments sheet was its only way in, and couldn't be opened with five or fewer holdings
 * (usability review, Dec 27 2026).
 *
 * Words carry every meaning (short or long term, up or down, a warning);
 * color only adds to them. No advice: what is, never what to do.
 */

const TERM = { short: 'Short-term', long: 'Long-term' };

function termWords(lot) {
  if (!lot.term) return 'Term unknown';
  if (lot.term === 'long') return 'Long-term';
  const d = lot.days_to_long;
  return `Short-term, long-term in ${d.toLocaleString('en-US')} ${d === 1 ? 'day' : 'days'} (${dateWithYear(lot.long_term_on)})`;
}

function tone(n) {
  return n > 0.004 ? 'money-gain' : n < -0.004 ? 'money-loss' : '';
}

function LotRow({ lot, security }) {
  // Shares moved in from another account (taxes._moved_in): the day they arrived is not the day bought.
  const when = lot.acquired ? `Bought ${dateWithYear(lot.acquired)}`
    : lot.moved_in ? `Moved in ${dateWithYear(lot.moved_in)}, date bought unknown` : 'Bought before the activity kept';
  return (
    <li className="money-row money-row-tight">
      <span className="money-row-main">
        <span className="money-row-name">{units(security, lot.quantity)}{lot.short ? ' (short position)' : ''}</span>
        <span className="money-row-sub">{when} · {termWords(lot)}</span>
      </span>
      <span className="money-hold-figures">
        <span className="money-row-amount">{lot.cost_basis != null ? `${usd(lot.cost_basis)} cost` : 'Cost unknown'}</span>
        {lot.gain != null && (
          <span className={`money-row-sub ${tone(lot.gain)}`.trim()}>{moveWords(lot.gain, null, { whole: false })}</span>
        )}
      </span>
    </li>
  );
}

/** A holding's lots, per account. `lots` is GET /holdings/{id}'s `tax_lots`. */
export function TaxLots({ lots, security }) {
  const positions = (lots?.positions || []).filter((p) => p.source !== 'none' || p.gap);
  if (!positions.length) return null;
  const count = positions.reduce((n, p) => n + p.lots.length, 0);
  const sources = lots.sources || {};
  const summary = positions.map((p) => sources[p.source]).filter(Boolean)[0] || '';
  return (
    <Fold id="money:holding-lots" title="Tax lots" count={count || null} level={3} titleClassName="money-h3"
      defaultOpen={false} summary={summary}>
      {positions.map((p) => (
        <section key={p.account_id} className="money-group" aria-label={`Lots in ${p.account_name}`}>
          {positions.length > 1 && <h4 className="money-alloc-h">{p.account_name}</h4>}
          <p className="money-dim money-small">{sources[p.source]}{p.gap ? `. ${p.gap}` : '.'}</p>
          {p.lots.length > 0 && (
            <ul className="money-rows" aria-label={`${security.ticker || security.name} lots in ${p.account_name}, oldest first`}>
              {p.lots.map((lot, i) => <LotRow key={`${lot.acquired}-${i}`} lot={lot} security={security} />)}
            </ul>
          )}
        </section>
      ))}
      <p className="money-dim money-small money-inv-note">
        Held more than a year is long-term. Assumed lots may differ from the brokerage’s own method. {lots.note}
      </p>
    </Fold>
  );
}

function Total({ label, t }) {
  return (
    <div>
      <dt>{label}</dt>
      <dd className="money-sum-stack">
        <span className={t.gain != null ? tone(t.gain) : ''}>
          {t.count === 0 ? 'No sales' : t.gain == null ? 'Cost unknown' : moveWords(t.gain, null, { whole: false })}
        </span>
        {t.unknown > 0 && (
          <span className="money-dim money-small money-block">
            {t.unknown} of {t.count} with no known cost ({usd(t.proceeds, { whole: true })} sold)
          </span>
        )}
      </dd>
    </div>
  );
}

const INCOME = [
  ['dividends', 'Dividends, not marked qualified'],
  ['qualified', 'Dividends, marked qualified'],
  ['interest', 'Interest'],
  ['cap_gain_short', 'Capital gain distributions, short-term'],
  ['cap_gain_long', 'Capital gain distributions, long-term'],
  ['staking', 'Coinbase staking rewards'],
  ['crypto_interest', 'Coinbase USDC interest'],
  ['rewards', 'Coinbase one-off rewards'],
];

function count(n, one, many) {
  return n ? `${n.toLocaleString('en-US')} ${n === 1 ? one : many}` : '';
}

function SaleRow({ s }) {
  const acquired = s.date_acquired === 'various' ? 'bought on several dates'
    : s.date_acquired ? `bought ${dateWithYear(s.date_acquired)}`
      : s.moved_in?.length ? `moved in ${s.moved_in.map(dateWithYear).join(', ')}, date bought unknown`
        : 'bought before the activity kept';
  return (
    <li className="money-row money-row-tight">
      <span className="money-row-main">
        <span className="money-row-name">{s.description}</span>
        <span className="money-row-sub">
          Sold {dateWithYear(s.date_sold)}, {acquired} · {s.term ? TERM[s.term] : 'Term unknown'} · {s.account_name}
          {s.method === 'average' ? ' · average cost' : ''}
        </span>
        {s.maybe_year_before && (
          <span className="money-small money-warn-text money-block" role="note">
            Dated the day it posted. If you sold it in December, it belongs to the year before.
          </span>
        )}
        {s.wash_sale.length > 0 && (
          <span className="money-small money-warn-text money-block" role="note">
            {`Possible wash sale: bought again ${s.wash_sale.map((b) => dateWithYear(b.date)).join(', ')}, within 30 days of this loss. Not adjusted here.`}
          </span>
        )}
      </span>
      <span className="money-hold-figures">
        <span className="money-row-amount">{s.proceeds != null ? usd(s.proceeds) : ''}</span>
        {s.gain != null
          ? <span className={`money-row-sub ${tone(s.gain)}`.trim()}>{moveWords(s.gain, null, { whole: false })}</span>
          : <span className="money-row-sub">Cost unknown</span>}
      </span>
    </li>
  );
}

/** A tax year read, and what the screen does with it. `first`: the year to open at (the server's choice
 *  without one: last year's until April 15). */
function useTaxYear(first = null) {
  const [answer, setAnswer] = useState(null);
  const [error, setError] = useState('');
  // An object, so pressing a year whose read failed asks again.
  const [asked, setAsked] = useState({ year: first });
  const partner = isPartner();
  useEffect(() => {
    if (partner) return undefined;
    let live = true;
    const { year } = asked;
    money.get('/taxes', year ? { params: { year } } : undefined)
      .then((d) => {
        if (!live) return;
        const good = d && Array.isArray(d.sales);
        if (good) setAnswer(d);
        setError(good ? '' : 'Could not read the tax year.');
      })
      // A year that couldn't be read keeps the one on screen, and its buttons to try again.
      .catch((err) => { if (live) setError(err.message || 'Could not read the tax year.'); });
    return () => { live = false; };
  }, [asked, partner]);
  const setYear = (year) => { setError(''); setAsked({ year }); };
  return { answer, error, setYear, retry: () => setYear(asked.year), partner };
}

function TaxBody({ answer, error, setYear }) {
  const [saved, setSaved] = useState('');
  const [busy, setBusy] = useState(false);

  const download = async () => {
    setBusy(true);
    setSaved('');
    try {
      const out = await money.get('/taxes/8949', { params: { year: answer.year } });
      saveCsv(out.filename, out.csv);
      setSaved(`Saved ${out.count.toLocaleString('en-US')} ${out.count === 1 ? 'row' : 'rows'} as ${out.filename}`);
    } catch (err) {
      setSaved(err.message || 'Could not make the file.');
    } finally {
      setBusy(false);
    }
  };

  const inc = answer.income || {};
  const left = answer.left_out || {};
  const leftWords = [count(left.sales, 'sale', 'sales'), count(left.income, 'income entry', 'income entries')]
    .filter(Boolean).join(' and ');
  const incomeRows = INCOME.filter(([k]) => inc[k]);
  const banks = inc.banks || [];
  const otherInterest = (inc.interest || 0) - banks.reduce((n, b) => n + b.interest, 0);
  return (
    <>
      {answer.years.length > 1 && (
        <div className="money-chips" role="group" aria-label="Tax year">
          {answer.years.map((y) => (
            <button key={y} type="button" className="money-chip" aria-pressed={answer.year === y}
              onClick={() => setYear(y)}>{y}</button>
          ))}
        </div>
      )}
      {error && <p className="money-error" role="alert">{error}</p>}
      <p className="money-small money-warn-text" role="note">Estimates: check your 1099-B. {answer.note}</p>
      <dl className="money-sum">
        <Total label="Short-term" t={answer.short} />
        <Total label="Long-term" t={answer.long} />
        {answer.unknown_term.count > 0 && <Total label="Term unknown" t={answer.unknown_term} />}
      </dl>
      {answer.wash_sales > 0 && (
        <p className="money-small money-warn-text" role="note">
          {answer.wash_sales} {answer.wash_sales === 1 ? 'loss has' : 'losses have'} a buy of the same security within 30 days. A wash sale can change what a loss counts for; Money doesn’t work that out.
        </p>
      )}
      {answer.next_january > 0 && (
        <p className="money-small money-warn-text" role="note">
          {count(answer.next_january, 'sale', 'sales')} posted in the first days of January {answer.year + 1}. If you sold in December, it belongs to {answer.year}: look under {answer.year + 1}.
        </p>
      )}
      {leftWords && (
        <p className="money-dim money-small">Left out: {leftWords} in retirement or other tax-advantaged accounts.</p>
      )}
      {answer.sales.length > 0 && (
        <ul className="money-rows" aria-label={`Sales in ${answer.year}, newest first`}>
          {answer.sales.map((s) => <SaleRow key={s.id} s={s} />)}
        </ul>
      )}
      <h4 className="money-alloc-h">Income in {answer.year}</h4>
      {incomeRows.length ? (
        <dl className="money-sum">
          {incomeRows.map(([k, label]) => (
            <div key={k}>
              <dt>{label}</dt>
              {k === 'interest' && banks.length > 0 ? (
                <dd className="money-sum-stack">
                  <span>{usd(inc[k])}</span>
                  {banks.map((b) => (
                    <span key={b.name} className="money-dim money-small money-block">{usd(b.interest)} from {b.name}</span>
                  ))}
                  {Math.abs(otherInterest) > 0.004 && (
                    <span className="money-dim money-small money-block">{usd(otherInterest)} from brokerages</span>
                  )}
                </dd>
              ) : <dd>{usd(inc[k])}</dd>}
            </div>
          ))}
        </dl>
      ) : <p className="money-dim">No dividends, interest or rewards kept for {answer.year}.</p>}
      <button type="button" className="money-link" onClick={download} disabled={busy} aria-busy={busy}>
        Download Form 8949-style table (CSV)
      </button>
      {saved && <p className="money-dim money-small" role="status">{saved}</p>}
      <p className="money-dim money-small money-inv-note">
        Sales are matched first in, first out over the activity kept{answer.since ? ` (since ${dateWithYear(answer.since)})` : ''}; where units go back further, their average cost before the sale, with no term. Sales go by the trade date where the brokerage gives one, else the day they posted. Your own and joint accounts. Crypto isn’t checked for wash sales. Coinbase rewards are valued when each arrived. Bank interest is each deposit the bank labels interest, by the day it posted: check it against that bank’s 1099-INT.
        {inc.unpriced > 0 ? ` ${inc.unpriced} income ${inc.unpriced === 1 ? 'entry came' : 'entries came'} without a dollar value and ${inc.unpriced === 1 ? 'isn’t' : 'aren’t'} counted.` : ''}
      </p>
    </>
  );
}

export default function TaxYear() {
  const { answer, error, setYear, partner } = useTaxYear();
  if (partner || !answer) return null;
  const { all, income } = answer;
  const summary = [
    all.count ? `${all.count} ${all.count === 1 ? 'sale' : 'sales'}` : 'No sales',
    all.gain != null ? moveWords(all.gain, null) : '',
    income?.total ? `${usd(income.total, { whole: true })} income` : '',
  ].filter(Boolean).join(' · ');
  return (
    <Fold id="money:inv-tax-year" title={`Tax year ${answer.year}`} level={3} titleClassName="money-h3"
      defaultOpen={false} summary={`${summary} · estimates`}>
      <TaxBody answer={answer} error={error} setYear={setYear} />
    </Fold>
  );
}

function TaxOpen({ first }) {
  const { answer, error, setYear, retry } = useTaxYear(first);
  const waiting = usePending(!answer && !error);
  if (error && !answer) {
    return (
      <>
        <p className="money-error" role="alert">{error}</p>
        <button type="button" className="btn" onClick={retry}>Try again</button>
      </>
    );
  }
  if (!answer || waiting) return waiting ? <Pending label="Adding up the tax year" /> : null;
  return (
    <div className="money-stack-tight">
      <h3 className="money-h3">Tax year {answer.year}</h3>
      <TaxBody answer={answer} error={error} setYear={setYear} />
    </div>
  );
}

/** "Tax year 2026", a row that opens it. His only, as the route is. */
export function TaxLink({ year }) {
  const [open, setOpen] = useState(false);
  if (isPartner()) return null;
  return (
    <>
      <button type="button" className="money-row money-row-tight money-row-open" onClick={() => setOpen(true)}>
        <span className="money-row-main">
          <span className="money-row-name">Tax year {year}</span>
          <span className="money-row-sub">Sales, dividends and bank interest, as estimates</span>
        </span>
        <Icon name="forward" />
      </button>
      <Sheet open={open} onClose={() => setOpen(false)} title="Taxes" titleId="money-tax-title" scope="section-money"
        closeLabel="Close taxes">
        {open && <TaxOpen first={year} />}
      </Sheet>
    </>
  );
}
