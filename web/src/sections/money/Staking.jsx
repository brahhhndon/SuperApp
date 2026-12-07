import { useEffect, useState } from 'react';
import { money } from '../../shared/api.js';
import Fold from '../../shared/Fold.jsx';
import { dateWithYear, monthName, units, usd } from './lib.js';

/**
 * Staking and rewards (roadmap X13, Nov 7): every coin Coinbase paid as a
 * reward, per coin, per year and per month, from GET /staking
 * (apps/money/staking.py). For each: the units received, what they were
 * worth when they arrived (Coinbase's own dollar value then), what they are
 * worth now, and a yearly yield on what is held where there is one.
 *
 * The 1099-DA leaves staking rewards out (IRS: "Do not report rewards and
 * staking payments on Form 1099-DA"), so this is the owner's own record;
 * the copy says so in a line, and that it isn't tax advice.
 *
 * Folded at first, inside the Investments sheet, remembered per device
 * (Fold.jsx). Lists, words and dollars only; no color says anything.
 */

const coin = (code, quantity) => units({ type: 'cryptocurrency', ticker: code }, quantity);
const pct = (f) => `${(f * 100).toLocaleString('en-US', { maximumFractionDigits: 1 })}%`;
const yearOf = (iso) => String(iso || '').slice(0, 4);

/**
 * What the ledger could not be sure of (Nov 14): a Coinbase type it doesn't
 * know, or staking rewards that stopped while "earn_payout" kept arriving.
 * Coinbase renames its types, and a rename must not empty the ledger without
 * a word, so these show even when no reward is counted.
 */
export function TypeWarnings({ ledger }) {
  const unknown = ledger?.unknown_types || [];
  if (!unknown.length && !ledger?.rewards_moved) return null;
  const counted = unknown.filter((t) => t.counted);
  const left = unknown.filter((t) => !t.counted);
  const list = (ts) => ts.map((t) => `“${t.type}” (${t.count})`).join(', ');
  return (
    <p className="money-small money-warn-text" role="note">
      {ledger.rewards_moved ? 'Staking rewards stopped arriving while Coinbase’s “earn_payout” kept coming; Coinbase may have renamed them, and those are counted in Dividends and rewards, not here.' : ''}
      {counted.length ? ` Counted here by their names, which Coinbase doesn’t list: ${list(counted)}.` : ''}
      {left.length ? ` Not counted, types Coinbase doesn’t list: ${list(left)}.` : ''}
    </p>
  );
}

function CoinRow({ c }) {
  const sub = [
    c.kinds.join(' and '),
    coin(c.code, c.units),
    `${c.count.toLocaleString('en-US')} ${c.count === 1 ? 'reward' : 'rewards'}`,
    c.yield != null ? `about ${pct(c.yield)} a year on the ${coin(c.code, c.held)} held` : '',
  ].filter(Boolean).join(' · ');
  return (
    <li className="money-row money-row-tight">
      <span className="money-row-main">
        <span className="money-row-name">{c.code}{c.also.length ? <span className="money-dim"> · with {c.also.join(', ')}</span> : null}</span>
        <span className="money-row-sub">{sub}</span>
      </span>
      <span className="money-hold-figures">
        <span className="money-row-amount">{usd(c.usd)} <span className="money-dim money-small">then</span></span>
        <span className="money-row-sub">{c.value_now != null ? `${usd(c.value_now)} now` : 'No price now'}</span>
      </span>
    </li>
  );
}

function Year({ ledger, year }) {
  const y = ledger.years.find((b) => b.key === year);
  const months = ledger.months.filter((m) => m.key.startsWith(`${year}-`));
  if (!y) return null;
  return (
    <>
      <p className="money-stat-note">
        {year}: {usd(y.usd)} received, {y.count.toLocaleString('en-US')} {y.count === 1 ? 'reward' : 'rewards'}, valued when each arrived
      </p>
      <ul className="money-rows" aria-label={`${year} by coin`}>
        {y.coins.map((c) => (
          <li key={c.code} className="money-row money-row-tight">
            <span className="money-row-main">
              <span className="money-row-name">{c.code}</span>
              <span className="money-row-sub">{coin(c.code, c.units)}</span>
            </span>
            <span className="money-row-amount">{usd(c.usd)}</span>
          </li>
        ))}
      </ul>
      <h4 className="money-alloc-h">{year} by month</h4>
      <ul className="money-rows" aria-label={`${year} by month, newest first`}>
        {months.map((m) => (
          <li key={m.key} className="money-row money-row-tight">
            <span className="money-row-main">
              <span className="money-row-name">{monthName(m.key)}</span>
              <span className="money-row-sub">{m.coins.map((c) => coin(c.code, c.units)).join(' · ')}</span>
            </span>
            <span className="money-row-amount">{usd(m.usd)}</span>
          </li>
        ))}
      </ul>
    </>
  );
}

export default function Staking() {
  const [ledger, setLedger] = useState(null);
  const [year, setYear] = useState(null);
  useEffect(() => {
    let live = true;
    money.get('/staking').then((d) => { if (live) setLedger(d && Array.isArray(d.coins) ? d : null); })
      .catch(() => { if (live) setLedger(null); });
    return () => { live = false; };
  }, []);
  if (!ledger?.coins?.length) return ledger ? <TypeWarnings ledger={ledger} /> : null;
  const shownYear = year && ledger.years.some((y) => y.key === year) ? year : ledger.years[0]?.key;
  const summary = `${usd(ledger.usd, { whole: true })} received since ${yearOf(ledger.since)}`
    + (ledger.value_now != null ? `, worth ${usd(ledger.value_now, { whole: true })} now` : '');
  return (
    <>
    {/* Outside the fold, so a closed fold can't hide it. */}
    <TypeWarnings ledger={ledger} />
    <Fold id="money:inv-staking" title="Staking and rewards" count={ledger.coins.length} level={3} titleClassName="money-h3"
      defaultOpen={false} summary={summary}>
      <p className="money-stat-note">
        {usd(ledger.usd)} in {ledger.count.toLocaleString('en-US')} rewards since {dateWithYear(ledger.since)}, valued when each arrived
        {ledger.value_now != null ? `; the same coins are worth ${usd(ledger.value_now)} now` : ''}.
      </p>
      <ul className="money-rows" aria-label="Rewards by coin">
        {ledger.coins.map((c) => <CoinRow key={c.code} c={c} />)}
      </ul>
      {ledger.years.length > 0 && (
        <>
          <div className="money-chips" role="group" aria-label="Year">
            {ledger.years.map((y) => (
              <button key={y.key} type="button" className="money-chip" aria-pressed={shownYear === y.key}
                onClick={() => setYear(y.key)}>{y.key}</button>
            ))}
          </div>
          <Year ledger={ledger} year={shownYear} />
        </>
      )}
      <p className="money-dim money-small money-inv-note">
        For your own records: Form 1099-DA doesn’t report staking rewards, so this ledger may be the only full list.
        Each is valued at Coinbase’s price when it arrived. A yield is the last year’s rewards over what you hold today.
        {ledger.without_price > 0 ? ` ${ledger.without_price} ${ledger.without_price === 1 ? 'coin has' : 'coins have'} no price now and ${ledger.without_price === 1 ? 'isn’t' : 'aren’t'} in “worth now”.` : ''}
        {ledger.unpriced > 0 ? ` ${ledger.unpriced} ${ledger.unpriced === 1 ? 'reward came' : 'rewards came'} without a dollar value and ${ledger.unpriced === 1 ? 'counts' : 'count'} as $0 then.` : ''}
        {' '}Not tax advice.
      </p>
    </Fold>
    </>
  );
}
